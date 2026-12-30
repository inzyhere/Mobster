"""Transactional operator request admission, rotation, and exact-action proof.

Only trusted operator HTTP adapters may use this module. All security checks,
nonce consumption, step-up receipt consumption, actual mutation and audit must
share the caller's transaction. Commit denials that spend an authenticated
nonce or record failed credentials. Do not expose generic SQL or raw tokens.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass,field,replace

from .operator_login import OperatorLogin,_b64,_from_token
from .operator_proof import request_context,token_digest,verify_device_proof


def _digest(raw):
    try:
        _from_token(raw)
        return token_digest(raw)
    except (ValueError,TypeError):
        return None


def _refresh_context(digest):
    return hashlib.sha256(b'Mobster operator refresh v1\0'+digest).digest()


@dataclass(frozen=True)
class OperatorAdmission:
    session_id: uuid.UUID
    account_id: uuid.UUID
    device_id: uuid.UUID
    generation: int
    factor_id: uuid.UUID
    access_digest: bytes=field(repr=False)
    context_sha256: bytes=field(repr=False)


class OperatorSessions:
    def __init__(self, login: OperatorLogin):
        self.login=login

    def _locked_authority(self,connection):
        authority=self.login.authority(connection)
        if authority is None:
            return None
        # One immutable owner, consistent account -> credential -> session
        # lock ordering with login and factor changes. Avoid locking the
        # read-only authority row, which would require mutation privileges.
        with connection.cursor() as cur:
            cur.execute("SELECT 1 FROM fluxhub_account WHERE account_id=%s AND account_status='active' FOR UPDATE",(authority.account_id,))
            if cur.fetchone() is None:
                return None
        return self.login.authority(connection)

    @staticmethod
    def _session(cur,authority,digest,kind):
        # For refresh, a spent token can identify a still-active family solely
        # so a proof from its enrolled device can revoke the compromised family.
        if kind=='refresh':
            predicate="(s.refresh_sha256=%s OR EXISTS (SELECT 1 FROM mobster_operator_spent_refresh r WHERE r.session_id=s.session_id AND r.refresh_sha256=%s))"
            args=(digest,digest)
        else:
            predicate="s.access_sha256=%s AND s.access_expires_at>clock_timestamp()"
            args=(digest,)
        cur.execute("""SELECT s.session_id,s.access_sha256,s.refresh_sha256
             FROM mobster_operator_session s WHERE s.account_id=%s AND s.generation=%s AND s.device_id=%s AND s.factor_id=%s
               AND s.revoked_at IS NULL AND s.absolute_expires_at>clock_timestamp()
               AND s.last_seen_at>clock_timestamp()-interval '15 minutes' AND """+predicate+" FOR UPDATE OF s",
                   (authority.account_id,authority.generation,authority.device_id,authority.factor_id,*args))
        row=cur.fetchone()
        return (row[0],bytes(row[1]),bytes(row[2])) if row else None

    def begin(self,connection,*,token,kind,context_sha256=None):
        """No privileges or idle extension from obtaining a short-lived nonce."""
        digest=_digest(token)
        if digest is None or kind not in ('request','refresh','step_up'):
            return None
        context=_refresh_context(digest) if kind=='refresh' else context_sha256
        if not isinstance(context,bytes) or len(context)!=32:
            return None
        authority=self._locked_authority(connection)
        if authority is None:
            return None
        with connection.cursor() as cur:
            session=self._session(cur,authority,digest,kind)
            if session is None:
                return None
            sid=session[0]
            cur.execute("""DELETE FROM mobster_operator_proof_challenge WHERE session_id=%s
                AND (expires_at<=clock_timestamp() OR consumed_at IS NOT NULL)""",(sid,))
            cur.execute("SELECT count(*) FROM mobster_operator_proof_challenge WHERE session_id=%s AND consumed_at IS NULL AND expires_at>clock_timestamp()",(sid,))
            if cur.fetchone()[0]>=8:
                return None
            challenge=secrets.token_urlsafe(32)
            cur.execute("""INSERT INTO mobster_operator_proof_challenge(challenge_sha256,account_id,generation,
              device_id,kind,session_id,context_sha256,expires_at) VALUES (%s,%s,%s,%s,%s,%s,%s,statement_timestamp()+interval '1 minute')""",
                (token_digest(challenge),authority.account_id,authority.generation,authority.device_id,kind,sid,context))
        result={'challenge':challenge,'accountId':str(authority.account_id),'deviceId':str(authority.device_id),
                'generation':authority.generation,'sessionId':str(sid),'contextSha256':_b64(context),'expiresInSeconds':60}
        if kind=='step_up':
            from webauthn import generate_authentication_options,options_to_json
            from webauthn.helpers.structs import PublicKeyCredentialDescriptor,UserVerificationRequirement
            opts=generate_authentication_options(rp_id=authority.rp_id,challenge=_from_token(challenge),
                  allow_credentials=[PublicKeyCredentialDescriptor(id=authority.credential_id)],
                  user_verification=UserVerificationRequirement.REQUIRED,timeout=60000)
            result['publicKey']=json.loads(options_to_json(opts))
        return result

    def _admit(self,connection,*,token,kind,challenge,signature_der,context_sha256=None):
        digest=_digest(token)
        challenge_digest=_digest(challenge)
        if digest is None or challenge_digest is None or kind not in ('request','refresh','step_up'):
            return None
        context=_refresh_context(digest) if kind=='refresh' else context_sha256
        if not isinstance(context,bytes) or len(context)!=32:
            return None
        authority=self._locked_authority(connection)
        if authority is None:
            return None
        with connection.cursor() as cur:
            session=self._session(cur,authority,digest,kind)
            if session is None:
                return None
            sid=session[0]
            if not verify_device_proof(authority.device_public_key,signature_der,
                 account_id=authority.account_id,generation=authority.generation,device_id=authority.device_id,
                 kind=kind,challenge=challenge,context_sha256=context,session_id=sid):
                return None
            cur.execute("""UPDATE mobster_operator_proof_challenge SET consumed_at=clock_timestamp(),consumed_xid=pg_current_xact_id()
                WHERE challenge_sha256=%s AND account_id=%s AND generation=%s AND device_id=%s AND kind=%s
                  AND session_id=%s AND context_sha256=%s AND consumed_at IS NULL AND expires_at>clock_timestamp()
                RETURNING challenge_sha256""",
                (challenge_digest,authority.account_id,authority.generation,authority.device_id,kind,sid,context))
            if cur.fetchone() is None:
                return None
        # An offline owner/credential change racing this request may not create
        # a durable usable authorization. Reproject current authority now and
        # again at sensitive action consumption.
        if self.login.authority(connection)!=authority:
            return None
        with connection.cursor() as cur:
            if self._session(cur,authority,digest,kind)!=session:
                return None
        return authority,session,context

    def authorize_request(self,connection,*,token,challenge,signature_der,method,raw_target,body):
        try:
            context=request_context(method,raw_target,body)
        except (ValueError,TypeError):
            return None
        admitted=self._admit(connection,token=token,kind='request',challenge=challenge,
                              signature_der=signature_der,context_sha256=context)
        if admitted is None:
            return None
        authority,session,_=admitted
        with connection.cursor() as cur:
            cur.execute('UPDATE mobster_operator_session SET last_seen_at=clock_timestamp() WHERE session_id=%s',(session[0],))
        return OperatorAdmission(session[0],authority.account_id,authority.device_id,authority.generation,
                                 authority.factor_id,session[1],context)

    def rotate(self,connection,*,token,challenge,signature_der):
        admitted=self._admit(connection,token=token,kind='refresh',challenge=challenge,signature_der=signature_der)
        if admitted is None:
            return None
        _,session,_=admitted
        old=_digest(token)
        with connection.cursor() as cur:
            if not secrets.compare_digest(old,session[2]):
                # Only possession of the pinned device plus a spent credential
                # can revoke this family, not an anonymous stolen old token.
                cur.execute('UPDATE mobster_operator_session SET revoked_at=clock_timestamp() WHERE session_id=%s',(session[0],))
                return None
            access,refresh=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
            cur.execute('INSERT INTO mobster_operator_spent_refresh(refresh_sha256,session_id) VALUES (%s,%s)',(old,session[0]))
            cur.execute("""UPDATE mobster_operator_session SET access_sha256=%s,refresh_sha256=%s,
               access_expires_at=least(absolute_expires_at,clock_timestamp()+interval '5 minutes'),last_seen_at=clock_timestamp()
              WHERE session_id=%s AND refresh_sha256=%s RETURNING greatest(0,floor(extract(epoch FROM access_expires_at-clock_timestamp())))::integer""",
                        (token_digest(access),token_digest(refresh),session[0],old))
            row=cur.fetchone()
            if row is None:
                raise RuntimeError('operator session rotation conflict')
        return {'audience':'mobster-operator','sessionId':str(session[0]),'accessToken':access,'refreshToken':refresh,
                'expiresInSeconds':row[0]}

    def step_up(self,connection,*,token,challenge,signature_der,action_sha256,credential,code):
        admitted=self._admit(connection,token=token,kind='step_up',challenge=challenge,
                signature_der=signature_der,context_sha256=action_sha256)
        if admitted is None:
            return None
        authority,session,context=admitted
        with connection.cursor() as cur:
            cur.execute('SELECT sign_count FROM mobster_operator_credential_state WHERE account_id=%s AND generation=%s FOR UPDATE',
                         (authority.account_id,authority.generation))
            row=cur.fetchone()
            if not row:
                return None
            counter=self.login._verify_passkey(authority,challenge,credential,row[0])
            if counter is None:
                return None
            cur.execute('UPDATE mobster_operator_credential_state SET sign_count=%s WHERE account_id=%s AND generation=%s',
                        (counter,authority.account_id,authority.generation))
        # Factor binding includes the consumed, unpredictable device/WebAuthn
        # nonce; receipt binding is the exact action including revision/body.
        digest=_digest(challenge)
        factor=self.login.factors.begin_proof(connection,authority.account_id,'operator','step_up',digest)
        if not factor or not self.login.factors.verify(connection,authority.account_id,'operator','step_up',digest,factor,code).accepted:
            return None
        current=self.login.authority(connection)
        if current!=replace(authority,sign_count=counter):
            return None
        receipt=secrets.token_urlsafe(32)
        with connection.cursor() as cur:
            # Recheck access/idle/absolute expiry after the credential proof.
            if self._session(cur,current,session[1],'request') is None:
                return None
            cur.execute("DELETE FROM mobster_operator_step_up WHERE session_id=%s AND (expires_at<=clock_timestamp() OR consumed_at IS NOT NULL)",(session[0],))
            cur.execute("""INSERT INTO mobster_operator_step_up(receipt_sha256,session_id,action_sha256,expires_at)
                     VALUES (%s,%s,%s,statement_timestamp()+interval '2 minutes')""",
                        (token_digest(receipt),session[0],context))
            cur.execute('UPDATE mobster_operator_session SET last_seen_at=clock_timestamp() WHERE session_id=%s',(session[0],))
        return {'receipt':receipt,'expiresInSeconds':120}

    def consume_step_up(self,connection,admission: OperatorAdmission,receipt):
        """Call within the transaction for the exact admitted sensitive action."""
        digest=_digest(receipt)
        if digest is None or not isinstance(admission,OperatorAdmission):
            return False
        authority=self._locked_authority(connection)
        if authority is None or (authority.account_id,authority.device_id,authority.generation,authority.factor_id)!=(
             admission.account_id,admission.device_id,admission.generation,admission.factor_id):
            return False
        with connection.cursor() as cur:
            session=self._session(cur,authority,admission.access_digest,'request')
            if session is None or session[0]!=admission.session_id:
                return False
            cur.execute("""UPDATE mobster_operator_step_up SET consumed_at=clock_timestamp(),consumed_xid=pg_current_xact_id()
              WHERE receipt_sha256=%s AND session_id=%s AND action_sha256=%s AND consumed_at IS NULL
                AND expires_at>clock_timestamp() RETURNING receipt_sha256""",
                        (digest,admission.session_id,admission.context_sha256))
            return cur.fetchone() is not None

    def logout(self,connection,admission):
        # Trusted adapter must have admitted the exact logout method/target.
        if not isinstance(admission,OperatorAdmission):
            return False
        authority=self._locked_authority(connection)
        if authority is None or authority.account_id!=admission.account_id:
            return False
        with connection.cursor() as cur:
            session=self._session(cur,authority,admission.access_digest,'request')
            if session is None or session[0]!=admission.session_id:
                return False
            cur.execute('UPDATE mobster_operator_session SET revoked_at=clock_timestamp() WHERE session_id=%s',(session[0],))
        return True
