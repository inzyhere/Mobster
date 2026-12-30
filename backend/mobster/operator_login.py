"""Independent owner login. No public registration, recovery, or HTTP routes.

All calls run in real transactions on an independently restricted runtime role.
Caller commits denied proofs so challenge consumption and attempt charges cannot
be rolled back. The offline authority and credential counter must already exist;
no runtime code bootstraps an owner, imports a consumer passkey or enrolls TOTP.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import uuid
from dataclasses import dataclass, field

from .factor_store import FactorStore
from .operator_proof import token_digest, verify_device_proof

# Same independently restricted-role principle as feature activation. Checking
# effective AND session role, transitive memberships, table and column ACLs
# denies privileged SET ROLE, owner, grantable and default-grant workarounds.
_AUTHORITY_SQL = """
WITH target AS (
 SELECT oid,relowner FROM pg_catalog.pg_class
 WHERE oid=pg_catalog.to_regclass('mobster_operator_authority')
   AND relkind='r' AND relpersistence='p'
), roles AS (
 SELECT oid,rolsuper,rolcreaterole,rolbypassrls FROM pg_catalog.pg_roles
 WHERE rolname IN (current_user,session_user)
    OR pg_catalog.pg_has_role(current_user,oid,'MEMBER')
    OR pg_catalog.pg_has_role(session_user,oid,'MEMBER')
)
SELECT a.account_id,a.generation,a.rp_id,a.origin,a.credential_id,a.credential_public_key,
       a.device_id,a.device_public_key,f.factor_id,s.sign_count
FROM mobster_operator_authority a
JOIN fluxhub_account u ON u.account_id=a.account_id AND u.account_status='active'
JOIN mobster_auth_factor f ON f.account_id=a.account_id AND f.purpose='operator' AND f.state='active'
JOIN mobster_operator_credential_state s ON s.account_id=a.account_id AND s.generation=a.generation
WHERE a.singleton AND a.enabled AND mobster_legacy_review_retired() AND a.rp_id=%s AND a.origin=%s
  AND NOT EXISTS (SELECT 1 FROM fluxhub_passkey_credential c WHERE c.credential_id=a.credential_id)
  AND EXISTS (SELECT 1 FROM target WHERE NOT EXISTS (
     SELECT 1 FROM roles WHERE rolsuper OR rolcreaterole OR rolbypassrls
        OR pg_catalog.pg_has_role(roles.oid,target.relowner,'MEMBER')
        OR pg_catalog.has_table_privilege(roles.oid,target.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
        OR pg_catalog.has_any_column_privilege(roles.oid,target.oid,'INSERT,UPDATE,REFERENCES')
  ))
"""


def _b64(value):
    return base64.urlsafe_b64encode(value).rstrip(b'=').decode('ascii')


def _from_token(value):
    token_digest(value)
    raw=base64.urlsafe_b64decode(value+'=')
    if len(raw)!=32 or _b64(raw)!=value:
        raise ValueError('noncanonical operator token')
    return raw


@dataclass(frozen=True)
class Authority:
    account_id: uuid.UUID
    generation: int
    rp_id: str
    origin: str
    credential_id: bytes=field(repr=False)
    credential_public_key: bytes=field(repr=False)
    device_id: uuid.UUID
    device_public_key: bytes=field(repr=False)
    factor_id: uuid.UUID
    sign_count: int

    @property
    def login_context(self):
        # Bind this passkey scope to the device challenge, with a length-framed
        # canonical JSON array (fixed lengths and UTF-8 ASCII config).
        scope=json.dumps([self.rp_id,self.origin,_b64(self.credential_id)],separators=(',',':')).encode('ascii')
        return hashlib.sha256(b'Mobster operator login v1\0'+scope).digest()


class OperatorLogin:
    def __init__(self, factors: FactorStore, *, rp_id: str, origin: str,
                 consumer_rp_id: str, consumer_origins: tuple[str,...], deployment_ready: bool=False):
        # Native Android origin must be the separately signed admin app. No
        # consumer RP or app origin, wildcard, request Host or caller override.
        if (rp_id!='admin.mobster.online' or rp_id==consumer_rp_id
                or not isinstance(origin,str) or not re.fullmatch(r'android:apk-key-hash:[A-Za-z0-9_-]{43}',origin)
                or origin in consumer_origins):
            raise ValueError('independent operator RP and APK origin required')
        self.factors=factors
        self.rp_id=rp_id
        self.origin=origin
        self.deployment_ready=deployment_ready is True

    def authority(self, connection):
        if not self.deployment_ready or getattr(connection,'autocommit',False):
            return None
        try:
            with connection.transaction(), connection.cursor() as cur:
                cur.execute(_AUTHORITY_SQL,(self.rp_id,self.origin))
                rows=cur.fetchall()
            if len(rows)!=1:
                return None
            a,g,rp,origin,cid,cose,dev,pub,factor,count=rows[0]
            return Authority(a,g,rp,origin,bytes(cid),bytes(cose),dev,bytes(pub),factor,count)
        except Exception:
            return None

    def begin(self, connection, device_id):
        authority=self.authority(connection)
        try:
            if authority is None or uuid.UUID(str(device_id))!=authority.device_id:
                return None
        except (ValueError,TypeError,AttributeError):
            return None
        from webauthn import generate_authentication_options,options_to_json
        from webauthn.helpers.structs import PublicKeyCredentialDescriptor,UserVerificationRequirement
        challenge=secrets.token_urlsafe(32)
        options=generate_authentication_options(rp_id=self.rp_id,challenge=_from_token(challenge),
                  allow_credentials=[PublicKeyCredentialDescriptor(id=authority.credential_id)],
                  user_verification=UserVerificationRequirement.REQUIRED,timeout=120000)
        with connection.cursor() as cur:
            # Serialize issuance and allow only one live login challenge per
            # provisioned owner, without an unbounded queue or sensitive logs.
            cur.execute('SELECT generation FROM mobster_operator_credential_state WHERE account_id=%s FOR UPDATE',(authority.account_id,))
            state=cur.fetchone()
            if state is None or state[0]!=authority.generation:
                return None
            cur.execute("""DELETE FROM mobster_operator_proof_challenge WHERE account_id=%s
                         AND kind='login' AND (expires_at<=clock_timestamp() OR consumed_at IS NOT NULL)""",(authority.account_id,))
            cur.execute("""SELECT 1 FROM mobster_operator_proof_challenge WHERE account_id=%s
                         AND kind='login' AND expires_at>clock_timestamp() AND consumed_at IS NULL""",(authority.account_id,))
            if cur.fetchone():
                return None
            cur.execute("""INSERT INTO mobster_operator_proof_challenge
              (challenge_sha256,account_id,generation,device_id,kind,context_sha256,expires_at)
              VALUES (%s,%s,%s,%s,'login',%s,statement_timestamp()+interval '2 minutes')""",
                        (token_digest(challenge),authority.account_id,authority.generation,authority.device_id,authority.login_context))
        return {'challenge':challenge,'accountId':str(authority.account_id),'deviceId':str(authority.device_id),
                'generation':authority.generation,'contextSha256':_b64(authority.login_context),
                'publicKey':json.loads(options_to_json(options)),'expiresInSeconds':120}

    @staticmethod
    def _verify_passkey(authority, challenge, credential, count):
        from webauthn import verify_authentication_response
        from webauthn.helpers import base64url_to_bytes
        try:
            if not isinstance(credential,dict) or base64url_to_bytes(credential['id'])!=authority.credential_id:
                return None
            response=credential['response']
            handle=response.get('userHandle')
            if handle is not None and base64url_to_bytes(handle)!=authority.account_id.bytes:
                return None
            verified=verify_authentication_response(credential=credential,expected_challenge=_from_token(challenge),
                   expected_rp_id=authority.rp_id,expected_origin=authority.origin,
                   credential_public_key=authority.credential_public_key,
                   credential_current_sign_count=count,require_user_verification=True)
            if verified.credential_id!=authority.credential_id:
                return None
            return verified.new_sign_count
        except Exception:
            return None

    def complete(self, connection, *, challenge, credential, signature_der, code):
        authority=self.authority(connection)
        if authority is None:
            return None
        # Validate device before consuming, preventing someone without the
        # verified device from invalidating the outstanding owner's challenge.
        if not verify_device_proof(authority.device_public_key,signature_der,
             account_id=authority.account_id,generation=authority.generation,device_id=authority.device_id,
             kind='login',challenge=challenge,context_sha256=authority.login_context):
            return None
        try:
            digest=token_digest(challenge)
        except ValueError:
            return None
        with connection.cursor() as cur:
            cur.execute("SELECT 1 FROM fluxhub_account WHERE account_id=%s AND account_status='active' FOR UPDATE",(authority.account_id,))
            if not cur.fetchone():
                return None
            cur.execute('SELECT sign_count,generation FROM mobster_operator_credential_state WHERE account_id=%s FOR UPDATE',(authority.account_id,))
            state=cur.fetchone()
            if not state or state[1]!=authority.generation:
                return None
            cur.execute("""UPDATE mobster_operator_proof_challenge SET consumed_at=clock_timestamp()
              WHERE challenge_sha256=%s AND account_id=%s AND generation=%s AND device_id=%s
                AND kind='login' AND context_sha256=%s AND session_id IS NULL
                AND consumed_at IS NULL AND expires_at>clock_timestamp() RETURNING challenge_sha256""",
                (digest,authority.account_id,authority.generation,authority.device_id,authority.login_context))
            if cur.fetchone() is None:
                return None
            counter=self._verify_passkey(authority,challenge,credential,state[0])
            if counter is None:
                return None
            cur.execute('UPDATE mobster_operator_credential_state SET sign_count=%s WHERE account_id=%s AND generation=%s',
                        (counter,authority.account_id,authority.generation))
        factor=self.factors.begin_proof(connection,authority.account_id,'operator','login',digest)
        if not factor or not self.factors.verify(connection,authority.account_id,'operator','login',digest,factor,code).accepted:
            return None
        # Re-read after primary and TOTP. Any concurrent offline revocation,
        # generation change or replacement fails closed here and on every use.
        current=self.authority(connection)
        if current is None or current!=Authority(authority.account_id,authority.generation,authority.rp_id,
            authority.origin,authority.credential_id,authority.credential_public_key,authority.device_id,
            authority.device_public_key,authority.factor_id,counter):
            return None
        access,refresh=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
        session_id=uuid.uuid4()
        with connection.cursor() as cur:
            # A fresh owner login invalidates earlier operator families, not
            # the consumer sessions. Raw tokens never enter storage.
            cur.execute("UPDATE mobster_operator_session SET revoked_at=clock_timestamp() WHERE account_id=%s AND revoked_at IS NULL",(authority.account_id,))
            cur.execute("""INSERT INTO mobster_operator_session(session_id,account_id,generation,device_id,factor_id,
                 access_sha256,refresh_sha256,absolute_expires_at,access_expires_at)
                 VALUES (%s,%s,%s,%s,%s,%s,%s,statement_timestamp()+interval '8 hours',statement_timestamp()+interval '5 minutes')""",
                       (session_id,authority.account_id,authority.generation,authority.device_id,authority.factor_id,
                        token_digest(access),token_digest(refresh)))
        return {'audience':'mobster-operator','sessionId':str(session_id),'accessToken':access,
                'refreshToken':refresh,'expiresInSeconds':300,'idleTimeoutSeconds':900,'absoluteTimeoutSeconds':28800}
