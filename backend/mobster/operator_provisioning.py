"""Offline-only owner enrollment primitives; no public route or activation.

The infrastructure custodian retains the original local registration bundle,
verifies the immutable owner and displayed device binding out of band, and
submits a verified registration response and fresh TOTP through a secure local
ceremony. Never accept enrollment from ordinary HTTP users or log its inputs.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
import uuid
import re
import struct
from dataclasses import dataclass,field

from cryptography.exceptions import InvalidSignature,UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn import generate_registration_options,options_to_json,verify_registration_response
from webauthn.helpers.structs import AuthenticatorSelectionCriteria,ResidentKeyRequirement,UserVerificationRequirement
from webauthn.helpers.cose import COSEAlgorithmIdentifier

from .operator_login import _b64,_from_token
from .operator_proof import _frame,token_digest
from .factor_crypto import FactorKeyring,matching_unused_step,new_seed,provisioning_uri

_RP='admin.mobster.online'
_ALGS=[COSEAlgorithmIdentifier.ECDSA_SHA_256]


def _key(raw):
    if not isinstance(raw,bytes) or not 64<=len(raw)<=256:
        raise ValueError('invalid operator device public key')
    key=serialization.load_der_public_key(raw)
    if (not isinstance(key,ec.EllipticCurvePublicKey) or not isinstance(key.curve,ec.SECP256R1)
        or key.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)!=raw):
        raise ValueError('invalid operator device public key')
    return key


@dataclass(frozen=True)
class EnrollmentBundle:
    account_id: uuid.UUID
    generation: int
    device_id: uuid.UUID
    device_public_key: bytes=field(repr=False)
    origin: str
    challenge: str=field(repr=False)
    expires_at: int
    public_key: dict=field(repr=False)

    def public_payload(self):
        return {'accountId':str(self.account_id),'generation':self.generation,'deviceId':str(self.device_id),
                'devicePublicKeySpki':_b64(self.device_public_key),'origin':self.origin,'challenge':self.challenge,
                'expiresAt':self.expires_at,'publicKey':self.public_key}


@dataclass(frozen=True)
class VerifiedEnrollment:
    bundle: EnrollmentBundle=field(repr=False)
    credential_id: bytes=field(repr=False)
    credential_public_key: bytes=field(repr=False)
    sign_count: int


def prepare_registration(account_id,device_id,device_public_key,origin,generation,*,consumer_rp,consumer_origins,now=None):
    a,d=uuid.UUID(str(account_id)),uuid.UUID(str(device_id))
    _key(device_public_key)
    if (type(generation) is not int or not 1<=generation<=2**63-1 or consumer_rp==_RP or
        not isinstance(origin,str) or not re.fullmatch(r'android:apk-key-hash:[A-Za-z0-9_-]{43}',origin)
        or origin in consumer_origins):
        raise ValueError('independent owner registration configuration required')
    token=secrets.token_urlsafe(32)
    opts=generate_registration_options(rp_id=_RP,rp_name='Mobster Admin',user_name='owner',
        user_display_name='Mobster owner',user_id=a.bytes,challenge=_from_token(token),timeout=300000,
        supported_pub_key_algs=_ALGS,authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,user_verification=UserVerificationRequirement.REQUIRED))
    return EnrollmentBundle(a,generation,d,device_public_key,origin,token,int(time.time() if now is None else now)+300,json.loads(options_to_json(opts)))


def enrollment_message(bundle: EnrollmentBundle,credential_json: str):
    if not isinstance(credential_json,str) or not 1<=len(credential_json.encode('utf-8'))<=65536:
        raise ValueError('invalid registration response')
    # Bind the exact Credential Manager response string, not a re-serialized
    # dictionary. A device signature for a different passkey cannot be reused.
    return b'Mobster operator enrollment v1\x00'+_frame((bundle.account_id.bytes,struct.pack('>Q',bundle.generation),
       bundle.device_id.bytes,token_digest(bundle.challenge),hashlib.sha256(bundle.device_public_key).digest(),
       _RP.encode('ascii'),bundle.origin.encode('ascii'),hashlib.sha256(credential_json.encode('utf-8')).digest()))


def verify_registration_bundle(bundle,credential_json,signature_der,*,now=None):
    if int(time.time() if now is None else now)>=bundle.expires_at:
        return None
    try:
        if not isinstance(signature_der,bytes) or not 8<=len(signature_der)<=72:
            return None
        _key(bundle.device_public_key).verify(signature_der,enrollment_message(bundle,credential_json),ec.ECDSA(hashes.SHA256()))
        result=verify_registration_response(credential=credential_json,expected_challenge=_from_token(bundle.challenge),
            expected_rp_id=_RP,expected_origin=bundle.origin,require_user_presence=True,
            require_user_verification=True,supported_pub_key_algs=_ALGS)
        if not result.user_verified:
            return None
        return VerifiedEnrollment(bundle,result.credential_id,result.credential_public_key,result.sign_count)
    except (InvalidSignature,UnsupportedAlgorithm,ValueError,TypeError,KeyError):
        return None
    except Exception:
        # Invalid WebAuthn response may contain credential data; never echo it.
        return None


def authenticator_setup():
    """Return seed and local-only otpauth URI; display only to the verified owner."""
    seed=new_seed()
    return seed,provisioning_uri(seed,'owner','operator')


def _offline_owner(cur):
    cur.execute("""SELECT current_user=session_user AND EXISTS (
      SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_roles r ON r.oid=c.relowner
      WHERE c.oid='mobster_operator_authority'::regclass AND r.rolname=session_user)""")
    if cur.fetchone()!=(True,):
        raise PermissionError('offline authority database owner required')


def _reference(value):
    if not isinstance(value,str) or not 1<=len(value.strip())<=256 or any(ord(c)<32 for c in value):
        raise ValueError('offline change reference required')
    return value.strip()


def provision_disabled(connection,verified: VerifiedEnrollment,keyring: FactorKeyring,seed,code,change_ref):
    """Atomically install proven credentials disabled. No activation operation."""
    if getattr(connection,'autocommit',False) or not isinstance(verified,VerifiedEnrollment):
        raise PermissionError('verified offline transaction required')
    ref=_reference(change_ref)
    b=verified.bundle
    if int(time.time())>=b.expires_at:
        raise ValueError('registration expired')
    with connection.cursor() as cur:
        _offline_owner(cur)
        cur.execute("SELECT 1 FROM fluxhub_account WHERE account_id=%s AND account_status='active' FOR UPDATE",(b.account_id,))
        if cur.fetchone() is None:
            raise PermissionError('verified owner unavailable')
        cur.execute("SELECT account_id,generation,enabled FROM mobster_operator_authority WHERE singleton FOR UPDATE")
        old=cur.fetchone()
        if old and (old[0]!=b.account_id or old[1]!=b.generation or old[2]):
            raise PermissionError('offline recovery lock required')
        if old is None and b.generation!=1:
            raise PermissionError('invalid initial generation')
        cur.execute("SELECT 1 FROM mobster_auth_factor WHERE account_id=%s AND purpose='operator'",(b.account_id,))
        if cur.fetchone():
            raise PermissionError('existing operator factor requires recovery')
        cur.execute("SELECT 1 FROM mobster_operator_credential_state WHERE account_id=%s",(b.account_id,))
        if cur.fetchone():
            raise PermissionError('existing operator credential requires recovery')
        cur.execute("SELECT 1 FROM fluxhub_passkey_credential WHERE credential_id=%s",(verified.credential_id,))
        if cur.fetchone():
            raise PermissionError('consumer credential cannot become operator')
        now=cur.execute("SELECT floor(extract(epoch FROM clock_timestamp()))::bigint").fetchone()[0]
        step=matching_unused_step(seed,code,unix_seconds=int(now),last_step=-1)
        if step is None:
            raise PermissionError('fresh operator authenticator proof required')
        factor_id=uuid.uuid4()
        sealed=keyring.seal(seed,account_id=b.account_id,factor_id=factor_id,purpose='operator')
        if old is None:
            cur.execute("""INSERT INTO mobster_operator_authority(account_id,generation,enabled,rp_id,origin,
                 credential_id,credential_public_key,device_id,device_public_key,change_ref)
                 VALUES (%s,%s,false,%s,%s,%s,%s,%s,%s,%s)""",
                (b.account_id,b.generation,_RP,b.origin,verified.credential_id,verified.credential_public_key,b.device_id,b.device_public_key,ref))
        else:
            cur.execute("""UPDATE mobster_operator_authority SET rp_id=%s,origin=%s,credential_id=%s,
              credential_public_key=%s,device_id=%s,device_public_key=%s,change_ref=%s,provisioned_at=clock_timestamp()
              WHERE singleton AND account_id=%s AND generation=%s AND NOT enabled""",
              (_RP,b.origin,verified.credential_id,verified.credential_public_key,b.device_id,b.device_public_key,ref,b.account_id,b.generation))
            if cur.rowcount!=1:
                raise PermissionError('operator authority changed')
        cur.execute("INSERT INTO mobster_operator_credential_state(account_id,generation,sign_count) VALUES (%s,%s,%s)",
                    (b.account_id,b.generation,verified.sign_count))
        cur.execute("""INSERT INTO mobster_auth_factor(factor_id,account_id,purpose,state,key_id,seed_nonce,seed_ciphertext,
          pending_expires_at,activated_at,last_step) VALUES (%s,%s,'operator','active',%s,%s,%s,
          clock_timestamp()+interval '1 minute',clock_timestamp(),%s)""",
          (factor_id,b.account_id,sealed.key_id,sealed.nonce,sealed.ciphertext,step))
        cur.execute("""INSERT INTO mobster_operator_audit(event_id,event_type,outcome,offline_subject_id,change_ref)
                  VALUES (%s,'owner_provisioned','success',%s,%s)""",(uuid.uuid4(),b.account_id,ref))
    # No seed, access token, verifier or signing credential is returned.
    return {'provisioned':True,'enabled':False,'generation':b.generation}


def recovery_lock(connection,confirmed_account_id,change_ref):
    """Out-of-band infrastructure-owner recovery. Lock, invalidate all
    operator sessions/proofs/factor and advance generation. No consumer changes,
    no self-enrollment, and no return to an enabled state here."""
    if getattr(connection,'autocommit',False):
        raise PermissionError('offline transaction required')
    account=uuid.UUID(str(confirmed_account_id))
    ref=_reference(change_ref)
    with connection.cursor() as cur:
        _offline_owner(cur)
        cur.execute("SELECT 1 FROM fluxhub_account WHERE account_id=%s FOR UPDATE",(account,))
        if cur.fetchone() is None:
            raise PermissionError('verified owner unavailable')
        cur.execute("""UPDATE mobster_operator_authority SET enabled=false,generation=generation+1,change_ref=%s
                      WHERE singleton AND account_id=%s RETURNING generation""",(ref,account))
        row=cur.fetchone()
        if not row:
            raise PermissionError('verified owner unavailable')
        cur.execute('DELETE FROM mobster_operator_session WHERE account_id=%s',(account,))
        cur.execute('DELETE FROM mobster_operator_proof_challenge WHERE account_id=%s',(account,))
        cur.execute('DELETE FROM mobster_operator_credential_state WHERE account_id=%s',(account,))
        cur.execute("DELETE FROM mobster_auth_factor WHERE account_id=%s AND purpose='operator'",(account,))
        cur.execute("DELETE FROM mobster_factor_attempt_budget WHERE account_id=%s AND purpose='operator'",(account,))
        cur.execute("""INSERT INTO mobster_operator_audit(event_id,event_type,outcome,offline_subject_id,change_ref)
                  VALUES (%s,'owner_recovery_locked','success',%s,%s)""",(uuid.uuid4(),account,ref))
        return {'enabled':False,'generation':row[0]}
