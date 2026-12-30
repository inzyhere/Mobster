import base64
import secrets
import unittest
import uuid
from unittest.mock import Mock

import cbor2
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn import generate_authentication_options,options_to_json
from webauthn.helpers.structs import PublicKeyCredentialDescriptor,UserVerificationRequirement
import json
from mobster.operator_login import Authority,OperatorLogin,_from_token
from backend.tests.test_native_accounts_postgres import TestAuthenticator,b64


class OperatorLoginTests(unittest.TestCase):
    def setUp(self):
        self.account=uuid.uuid4()
        self.rp='admin.mobster.online'
        self.origin='android:apk-key-hash:'+b64(secrets.token_bytes(32))
        self.authenticator=TestAuthenticator(origin=self.origin)
        self.authenticator.rp=self.rp
        self.authenticator.handle=b64(self.account.bytes)
        point=self.authenticator.key.public_key().public_numbers()
        cose=cbor2.dumps({1:2,3:-7,-1:1,-2: point.x.to_bytes(32,'big'),-3:point.y.to_bytes(32,'big')})
        dev=ec.generate_private_key(ec.SECP256R1())
        self.authority=Authority(self.account,1,self.rp,self.origin,self.authenticator.id,cose,uuid.uuid4(),
          dev.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo),uuid.uuid4(),0)
        self.factors=Mock()

    def login(self,**kwargs):
        return OperatorLogin(self.factors,rp_id=self.rp,origin=self.origin,consumer_rp_id='mobster.online',
                             consumer_origins=('https://mobster.online',),**kwargs)

    def options(self):
        nonce=secrets.token_urlsafe(32)
        options=generate_authentication_options(rp_id=self.rp,challenge=_from_token(nonce),
                allow_credentials=[PublicKeyCredentialDescriptor(id=self.authority.credential_id)],
                user_verification=UserVerificationRequirement.REQUIRED)
        return nonce,{'publicKey':json.loads(options_to_json(options))}

    def test_actual_operator_webauthn_requires_device_origin_rp_and_subject(self):
        nonce,options=self.options()
        credential=self.authenticator.response(options,False)
        self.assertEqual(self.login()._verify_passkey(self.authority,nonce,credential,0),1)
        self.assertIsNone(self.login()._verify_passkey(self.authority,nonce,credential,1))
        self.assertIsNone(self.login()._verify_passkey(self.authority,secrets.token_urlsafe(32),credential,0))
        self.authenticator.origin='https://mobster.online'
        self.assertIsNone(self.login()._verify_passkey(self.authority,nonce,self.authenticator.response(options,False),0))
        self.authenticator.origin=self.origin
        self.authenticator.rp='mobster.online'
        self.assertIsNone(self.login()._verify_passkey(self.authority,nonce,self.authenticator.response(options,False),0))
        self.authenticator.rp=self.rp
        self.authenticator.handle=b64(uuid.uuid4().bytes)
        self.assertIsNone(self.login()._verify_passkey(self.authority,nonce,self.authenticator.response(options,False),0))

    def test_defaults_off_and_reject_consumer_configuration(self):
        db=Mock()
        self.assertIsNone(self.login().begin(db,self.authority.device_id))
        self.assertIsNone(self.login().complete(db,challenge='x',credential={},signature_der=b'',code='000000'))
        db.cursor.assert_not_called()
        for rp,origin,consumer_rp,consumer_origins in ((self.rp,self.origin,self.rp,()),
                (self.rp,self.origin,'mobster.online',(self.origin,)),('mobster.online',self.origin,'mobster.online',()),
                (self.rp,'https://mobster.online','mobster.online',())):
            with self.assertRaises(ValueError): OperatorLogin(self.factors,rp_id=rp,origin=origin,consumer_rp_id=consumer_rp,consumer_origins=consumer_origins)

    def test_invalid_device_never_checks_primary_or_totp(self):
        login=self.login(deployment_ready=True)
        login.authority=Mock(return_value=self.authority)
        db=Mock()
        self.assertIsNone(login.complete(db,challenge=secrets.token_urlsafe(32),credential={},signature_der=b'wrong',code='123456'))
        db.cursor.assert_not_called()
        self.factors.begin_proof.assert_not_called()
