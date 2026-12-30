"""Consumer authenticator management and restricted recovery reset.

Only trusted runtime code may call this service. Initial enrollment requires
both deployment readiness and the operator-owned, read-only release switch.
Disabling the enrollment switch never disables enforcement or recovery of an
already active authenticator. No operator privileges are granted here.
"""
from __future__ import annotations

import hashlib
import secrets

from .auth_service import PasswordAuthService, InvalidCredentials
from .factor_login import FactorUnavailable, _opaque_digest

from .feature_activation import active as activation_active


class EnrollmentUnavailable(Exception):
    pass


class ConsumerFactorManagement:
    def __init__(self, store, *, enrollment_ready=False):
        self.store=store
        self.enrollment_ready=enrollment_ready is True

    def _available(self,cur):
        return bool(self.store and self.enrollment_ready
                    and activation_active(cur,"consumer_authenticator_enrollment"))

    def _require_store(self):
        if self.store is None:
            raise FactorUnavailable("authenticator key custody unavailable")

    @staticmethod
    def _session(cur,account_id,access_token,recent=False):
        token_digest=_opaque_digest(access_token)
        if token_digest is None:
            raise InvalidCredentials("native sign-in required")
        if recent:
            PasswordAuthService.require_confirmation(cur,account_id,access_token)
        cur.execute("""
            SELECT s.session_id,a.username FROM fluxhub_auth_session s JOIN fluxhub_account a USING(account_id)
            WHERE s.account_id=%s AND s.access_token_sha256=%s AND s.revoked_at IS NULL
              AND s.access_expires_at>clock_timestamp() AND a.account_status='active'
              AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id)
            """,(account_id,token_digest))
        row=cur.fetchone()
        if not row:
            raise InvalidCredentials("native sign-in required")
        return row

    @staticmethod
    def _session_binding(session_id):
        return hashlib.sha256(b"mobster-consumer-enrollment-v1\0"+str(session_id).encode("ascii")).digest()

    @staticmethod
    def _factor(cur,account_id):
        cur.execute("""SELECT factor_id,activated_at FROM mobster_auth_factor
            WHERE account_id=%s AND purpose='consumer' AND state='active'""",(account_id,))
        return cur.fetchone()

    def status(self,connection,account_id,access_token):
        with connection.cursor() as cur:
            self._session(cur,account_id,access_token)
            row=self._factor(cur,account_id)
            available=self._available(cur)
            left=0
            if row:
                cur.execute("SELECT count(*) FROM mobster_factor_recovery_code WHERE factor_id=%s AND consumed_at IS NULL",(row[0],))
                left=int(cur.fetchone()[0])
            return {"enabled":bool(row),"enrollmentAvailable":available,
                    "activatedAt":row[1].isoformat() if row else None,"recoveryCodesRemaining":left}

    def begin(self,connection,account_id,access_token):
        with connection.cursor() as cur:
            session,username=self._session(cur,account_id,access_token,recent=True)
            if not self._available(cur):
                raise EnrollmentUnavailable("authenticator enrollment unavailable")
        e=self.store.begin_initial_enrollment(connection,account_id,"consumer",self._session_binding(session),username)
        return {"enrollmentId":e.challenge,"setupUri":e.setup_uri,"expiresInSeconds":600}

    def confirm(self,connection,account_id,access_token,enrollment,code):
        with connection.cursor() as cur:
            session,_=self._session(cur,account_id,access_token,recent=True)
            if not self._available(cur):
                raise EnrollmentUnavailable("authenticator enrollment unavailable")
        proof=self.store.verify(connection,account_id,"consumer","enroll",self._session_binding(session),enrollment,code)
        if not proof.accepted:
            return None
        with connection.cursor() as cur:
            PasswordAuthService._audit(cur,account_id,None,"credential_changed","success",{"action":"authenticator_enabled"})
        return {"enabled":True,"recoveryCodes":list(proof.recovery_codes),"signInRequired":True}

    def disable(self,connection,account_id,access_token):
        with connection.cursor() as cur:
            self._session(cur,account_id,access_token,recent=True)
            if not self._factor(cur,account_id):
                raise InvalidCredentials("authenticator is not active")
            PasswordAuthService.revoke_account_sessions(cur,account_id)
            # Delete seed ciphertext and codes; audit retains only action.
            cur.execute("DELETE FROM mobster_auth_factor WHERE account_id=%s AND purpose='consumer'",(account_id,))
            PasswordAuthService._audit(cur,account_id,None,"credential_changed","success",{"action":"authenticator_disabled"})
        return {"enabled":False,"signInRequired":True}

    def regenerate_backups(self,connection,account_id,access_token):
        with connection.cursor() as cur:
            self._session(cur,account_id,access_token,recent=True)
            factor=self._factor(cur,account_id)
            if not factor:
                raise InvalidCredentials("authenticator is not active")
            codes=self.store._replace_recovery_codes(cur,factor[0]) if self.store else None
            if codes is None:
                raise FactorUnavailable("authenticator verification unavailable")
            PasswordAuthService.revoke_account_sessions(cur,account_id)
            PasswordAuthService._audit(cur,account_id,None,"credential_changed","success",{"action":"authenticator_backups_replaced"})
        return {"enabled":True,"recoveryCodes":list(codes),"signInRequired":True}

    @staticmethod
    def _challenge_subject(cur,digest,binding,kind):
        cur.execute("""SELECT account_id FROM mobster_factor_challenge
           WHERE challenge_sha256=%s AND binding_sha256=%s AND purpose='consumer'
             AND kind=%s AND consumed_at IS NULL AND expires_at>clock_timestamp()""",(digest,binding,kind))
        row=cur.fetchone()
        return row[0] if row else None

    def begin_recovery(self,connection,challenge,binding_token):
        self._require_store()
        digest,binding=_opaque_digest(challenge),_opaque_digest(binding_token)
        if digest is None or binding is None:
            return None
        with connection.cursor() as cur:
            owner=self._challenge_subject(cur,digest,binding,"login")
            if owner is None:
                return None
            PasswordAuthService.lock_account(cur,owner)
            cur.execute("""UPDATE mobster_factor_challenge SET consumed_at=clock_timestamp()
                WHERE challenge_sha256=%s AND binding_sha256=%s AND account_id=%s
                  AND purpose='consumer' AND kind='login' AND consumed_at IS NULL
                  AND expires_at>clock_timestamp()
                RETURNING account_id""",(digest,binding,owner))
            if not cur.fetchone():
                return None
        recovery=self.store.begin_proof(connection,owner,"consumer","recovery",binding)
        if not recovery:
            return None
        return {"recoveryRequired":True,"challenge":recovery,"bindingToken":binding_token,"expiresInSeconds":180}

    def prove_recovery(self,connection,challenge,binding_token,code):
        self._require_store()
        digest,binding=_opaque_digest(challenge),_opaque_digest(binding_token)
        if digest is None or binding is None:
            return None
        with connection.cursor() as cur:
            owner=self._challenge_subject(cur,digest,binding,"recovery")
        if owner is None:
            return None
        proof=self.store.verify(connection,owner,"consumer","recovery",binding,challenge,code)
        if not proof.accepted:
            return None
        ticket=secrets.token_urlsafe(32)
        with connection.cursor() as cur:
            cur.execute("DELETE FROM mobster_factor_reset_ticket WHERE account_id=%s",(owner,))
            cur.execute("""INSERT INTO mobster_factor_reset_ticket(ticket_sha256,account_id,expires_at)
               VALUES(%s,%s,clock_timestamp()+interval '10 minutes')""",(_opaque_digest(ticket),owner))
            PasswordAuthService._audit(cur,owner,None,"credential_changed","success",{"action":"authenticator_recovery_authorized"})
        return {"resetRequired":True,"resetTicket":ticket,"expiresInSeconds":600}

    @staticmethod
    def _lock_reset(cur,ticket):
        digest=_opaque_digest(ticket)
        if digest is None:
            return None
        cur.execute("""SELECT account_id FROM mobster_factor_reset_ticket
            WHERE ticket_sha256=%s AND consumed_at IS NULL AND expires_at>clock_timestamp()""",(digest,))
        row=cur.fetchone()
        if not row:
            return None
        owner=row[0]
        PasswordAuthService.lock_account(cur,owner)
        cur.execute("""SELECT t.account_id,a.username FROM mobster_factor_reset_ticket t
            JOIN fluxhub_account a USING(account_id) WHERE t.ticket_sha256=%s
            AND t.consumed_at IS NULL AND t.expires_at>clock_timestamp()
            FOR UPDATE OF t""",(digest,))
        row=cur.fetchone()
        return (row[0],row[1],digest) if row else None

    def start_reset(self,connection,ticket):
        self._require_store()
        with connection.cursor() as cur:
            context=self._lock_reset(cur,ticket)
            if context is None:
                return None
        owner,username,digest=context
        e=self.store.begin_replacement_after_reset(connection,owner,digest,username)
        return {"enrollmentId":e.challenge,"setupUri":e.setup_uri,"expiresInSeconds":600}

    def finish_reset(self,connection,ticket,enrollment,code):
        self._require_store()
        with connection.cursor() as cur:
            context=self._lock_reset(cur,ticket)
            if context is None:
                return None
        owner,_,digest=context
        proof=self.store.verify(connection,owner,"consumer","reset_enroll",digest,enrollment,code)
        if not proof.accepted:
            return None
        with connection.cursor() as cur:
            cur.execute("UPDATE mobster_factor_reset_ticket SET consumed_at=clock_timestamp() WHERE ticket_sha256=%s AND consumed_at IS NULL",(digest,))
            if cur.rowcount!=1:
                raise InvalidCredentials("reset state changed")
            PasswordAuthService._audit(cur,owner,None,"credential_changed","success",{"action":"authenticator_reset"})
        return {"enabled":True,"recoveryCodes":list(proof.recovery_codes),"signInRequired":True}
