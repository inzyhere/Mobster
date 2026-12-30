"""Transactional native factor proofs for future auth integration.

This module has no HTTP routes and no ability to issue a consumer or operator
session. Trusted callers must establish primary proof, bind the challenge to
that proof and a server-resolved immutable subject, and commit the result
(including failures) in the same transaction as the authorized next action.
Do not call enrollment mutations from production until all credential paths
enforce the factor and the recovery ceremony has been independently verified.
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass, field

from .factor_crypto import (
    FactorKeyring, SealedSeed, VALID_PURPOSES, matching_unused_step, new_seed,
    new_recovery_code, provisioning_uri, recovery_digest, recovery_matches,
)

_KINDS = frozenset({"enroll", "login", "step_up", "recovery", "reset_enroll"})


@dataclass(frozen=True)
class Enrollment:
    challenge: str = field(repr=False)
    setup_uri: str = field(repr=False)


@dataclass(frozen=True)
class FactorResult:
    accepted: bool
    recovery_codes: tuple[str, ...] = field(default=(), repr=False)


def _digest(token: str) -> bytes:
    if not isinstance(token, str) or not token.isascii() or not 32 <= len(token) <= 128:
        raise ValueError("invalid factor challenge")
    return hashlib.sha256(token.encode("ascii")).digest()


def _context(account_id, purpose, kind, binding):
    if purpose not in VALID_PURPOSES or kind not in _KINDS or (kind=="reset_enroll" and purpose!="consumer"):
        raise ValueError("invalid factor context")
    if not isinstance(binding, bytes) or len(binding) != 32:
        raise ValueError("invalid primary binding")
    return uuid.UUID(str(account_id))


def _require_transaction(connection):
    if getattr(connection, "autocommit", False):
        raise ValueError("factor proof requires a transaction")


def _lock_account(cursor, account_id):
    cursor.execute("SELECT 1 FROM fluxhub_account WHERE account_id=%s AND account_status='active' FOR UPDATE", (account_id,))
    return cursor.fetchone() is not None


def _challenge(cursor, account_id, purpose, kind, binding, factor_id, seconds):
    token = secrets.token_urlsafe(32)
    cursor.execute("""
        INSERT INTO mobster_factor_challenge
          (challenge_sha256,factor_id,account_id,purpose,kind,binding_sha256,expires_at)
        VALUES (%s,%s,%s,%s,%s,%s,clock_timestamp()+(%s*interval '1 second'))
        """, (_digest(token), factor_id, account_id, purpose, kind, binding, seconds))
    return token


class FactorStore:
    def __init__(self, keyring: FactorKeyring):
        self.keyring = keyring

    def begin_initial_enrollment(self, connection, account_id, purpose: str, binding: bytes,
                                 account_label: str) -> Enrollment:
        """Initial only. Replacement/disable require a separate full-proof flow.

        Caller MUST verify recent primary proof and feature readiness before
        calling. Operator bootstrap needs an additional offline owner binding.
        """
        return self._begin_enrollment(connection,account_id,purpose,binding,account_label,False)

    def begin_replacement_after_reset(self,connection,account_id,binding,account_label):
        """Only called after server verification of a restricted reset ticket."""
        return self._begin_enrollment(connection,account_id,"consumer",binding,account_label,True)

    def _begin_enrollment(self,connection,account_id,purpose,binding,account_label,replacement):
        _require_transaction(connection)
        kind="reset_enroll" if replacement else "enroll"
        account_id = _context(account_id, purpose, kind, binding)
        with connection.cursor() as cur:
            if not _lock_account(cur, account_id):
                raise ValueError("factor unavailable")
            cur.execute("SELECT 1 FROM mobster_auth_factor WHERE account_id=%s AND purpose=%s AND state='active'", (account_id,purpose))
            if (cur.fetchone() is not None) != replacement:
                raise ValueError("factor state changed")
            cur.execute("""
                DELETE FROM mobster_auth_factor WHERE account_id=%s AND purpose=%s
                  AND state='pending'
                """, (account_id,purpose))
            factor_id = uuid.uuid4()
            seed = new_seed()
            sealed = self.keyring.seal(seed, account_id=account_id, factor_id=factor_id, purpose=purpose)
            uri = provisioning_uri(seed, account_label, purpose)
            cur.execute("""
                INSERT INTO mobster_auth_factor
                  (factor_id,account_id,purpose,state,key_id,seed_nonce,seed_ciphertext,pending_expires_at)
                VALUES (%s,%s,%s,'pending',%s,%s,%s,clock_timestamp()+interval '10 minutes')
                """, (factor_id,account_id,purpose,sealed.key_id,sealed.nonce,sealed.ciphertext))
            token = _challenge(cur,account_id,purpose,kind,binding,factor_id,600)
        return Enrollment(token,uri)

    def begin_proof(self, connection, account_id, purpose: str, kind: str, binding: bytes) -> str | None:
        """Called only after verified primary proof, not as public account lookup."""
        _require_transaction(connection)
        account_id = _context(account_id,purpose,kind,binding)
        if kind in {"enroll","reset_enroll"}:
            raise ValueError("invalid proof kind")
        with connection.cursor() as cur:
            if not _lock_account(cur,account_id):
                return None
            cur.execute("SELECT factor_id FROM mobster_auth_factor WHERE account_id=%s AND purpose=%s AND state='active' FOR UPDATE", (account_id,purpose))
            row=cur.fetchone()
            if not row:
                return None
            # A new challenge of the same purpose revokes the prior pending one.
            # The account-level attempt budget is deliberately NOT reset.
            cur.execute("""
                UPDATE mobster_factor_challenge SET consumed_at=clock_timestamp()
                WHERE account_id=%s AND purpose=%s AND kind=%s
                  AND consumed_at IS NULL AND expires_at>clock_timestamp()
                """,(account_id,purpose,kind))
            return _challenge(cur,account_id,purpose,kind,binding,row[0],180)

    @staticmethod
    def _charge_budget(cur,account_id,purpose):
        cur.execute("""
            INSERT INTO mobster_factor_attempt_budget(account_id,purpose,attempts)
            VALUES (%s,%s,1)
            ON CONFLICT(account_id,purpose) DO UPDATE SET
              attempts=CASE WHEN mobster_factor_attempt_budget.window_start<=clock_timestamp()-interval '15 minutes'
                            THEN 1 ELSE mobster_factor_attempt_budget.attempts+1 END,
              window_start=CASE WHEN mobster_factor_attempt_budget.window_start<=clock_timestamp()-interval '15 minutes'
                                THEN clock_timestamp() ELSE mobster_factor_attempt_budget.window_start END
            WHERE mobster_factor_attempt_budget.attempts<10
               OR mobster_factor_attempt_budget.window_start<=clock_timestamp()-interval '15 minutes'
            RETURNING attempts
            """,(account_id,purpose))
        return cur.fetchone() is not None

    def verify(self,connection,account_id,purpose: str,kind: str,binding: bytes,
               challenge: str,code: str) -> FactorResult:
        """Consume one scoped proof. Failed attempts return normally: COMMIT them.

        Enrollment success creates an active factor and one-time recovery codes
        only; revoke pre-existing sessions in the same transaction. Login or
        step-up success grants no token here. Recovery success consumes exactly
        one backup code and MUST result only in a restricted reset ceremony
        from the integrating authentication service, never a full session.
        """
        _require_transaction(connection)
        account_id=_context(account_id,purpose,kind,binding)
        try:
            digest=_digest(challenge)
        except ValueError:
            return FactorResult(False)
        with connection.cursor() as cur:
            if not _lock_account(cur,account_id):
                return FactorResult(False)
            cur.execute("""
                SELECT c.factor_id,c.attempts,f.state,f.key_id,f.seed_nonce,f.seed_ciphertext,
                       f.last_step,floor(extract(epoch FROM clock_timestamp()))::bigint
                FROM mobster_factor_challenge c JOIN mobster_auth_factor f USING(factor_id,account_id,purpose)
                WHERE c.challenge_sha256=%s AND c.account_id=%s AND c.purpose=%s AND c.kind=%s
                  AND c.binding_sha256=%s AND c.consumed_at IS NULL AND c.expires_at>clock_timestamp()
                  AND c.attempts<5
                  AND ((c.kind IN ('enroll','reset_enroll') AND f.state='pending' AND f.pending_expires_at>clock_timestamp())
                       OR (c.kind NOT IN ('enroll','reset_enroll') AND f.state='active'))
                FOR UPDATE OF c,f
                """,(digest,account_id,purpose,kind,binding))
            row=cur.fetchone()
            if not row or not self._charge_budget(cur,account_id,purpose):
                return FactorResult(False)
            factor_id,_,_,key_id,nonce,cipher,last_step,now=row
            cur.execute("UPDATE mobster_factor_challenge SET attempts=attempts+1 WHERE challenge_sha256=%s",(digest,))
            if kind=="recovery":
                # Check all still-live codes before any state mutation.
                cur.execute("SELECT slot,salt,digest FROM mobster_factor_recovery_code WHERE factor_id=%s AND consumed_at IS NULL ORDER BY slot FOR UPDATE",(factor_id,))
                matches=[r[0] for r in cur.fetchall() if recovery_matches(code,bytes(r[1]),bytes(r[2]))]
                if len(matches)!=1:
                    return FactorResult(False)
                cur.execute("UPDATE mobster_factor_recovery_code SET consumed_at=clock_timestamp() WHERE factor_id=%s AND slot=%s AND consumed_at IS NULL",(factor_id,matches[0]))
                # Invalidate every active consumer session when recovery succeeds.
                # The operator service must separately revoke its audience; it is
                # not implemented and cannot be issued from this store.
                if purpose=="consumer":
                    self._revoke_consumer_sessions(cur,account_id)
            else:
                seed=self.keyring.open(SealedSeed(key_id,bytes(nonce),bytes(cipher)),
                                        account_id=account_id,factor_id=factor_id,purpose=purpose)
                step=matching_unused_step(seed,code,unix_seconds=int(now),last_step=last_step)
                if step is None:
                    return FactorResult(False)
                cur.execute("UPDATE mobster_auth_factor SET last_step=%s WHERE factor_id=%s AND last_step<%s",(step,factor_id,step))
                if cur.rowcount != 1:
                    return FactorResult(False)
            cur.execute("UPDATE mobster_factor_challenge SET consumed_at=clock_timestamp(), proof_verified_at=clock_timestamp() WHERE challenge_sha256=%s",(digest,))
            if kind not in {"enroll","reset_enroll"}:
                return FactorResult(True)
            if purpose=="consumer":
                self._revoke_consumer_sessions(cur,account_id)
            if kind=="reset_enroll":
                # Clear previous encrypted seed and backup codes. Access sessions
                # were revoked first, so ON DELETE SET NULL cannot grant access.
                cur.execute("""DELETE FROM mobster_auth_factor
                    WHERE account_id=%s AND purpose='consumer' AND state='active'""",(account_id,))
                if cur.rowcount!=1:
                    raise ValueError("factor state changed")
            cur.execute("UPDATE mobster_auth_factor SET state='active',activated_at=clock_timestamp() WHERE factor_id=%s AND state='pending'",(factor_id,))
            return FactorResult(True,self._replace_recovery_codes(cur,factor_id))

    @staticmethod
    def _replace_recovery_codes(cur,factor_id):
        cur.execute("DELETE FROM mobster_factor_recovery_code WHERE factor_id=%s",(factor_id,))
        codes=tuple(new_recovery_code() for _ in range(10))
        for slot,backup in enumerate(codes):
            salt=secrets.token_bytes(16)
            cur.execute("INSERT INTO mobster_factor_recovery_code(factor_id,slot,salt,digest) VALUES (%s,%s,%s,%s)",(factor_id,slot,salt,recovery_digest(backup,salt)))
        return codes

    @staticmethod
    def _revoke_consumer_sessions(cur,account_id):
        cur.execute("UPDATE fluxhub_auth_session SET revoked_at=clock_timestamp() WHERE account_id=%s AND revoked_at IS NULL",(account_id,))
        cur.execute("""UPDATE mobster_factor_challenge SET consumed_at=clock_timestamp()
            WHERE account_id=%s AND purpose='consumer' AND consumed_at IS NULL""", (account_id,))
