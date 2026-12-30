import json,secrets,time,unittest,uuid
from dataclasses import replace
from unittest.mock import Mock,MagicMock
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from mobster.operator_provisioning import prepare_registration,verify_registration_bundle,enrollment_message,authenticator_setup,provision_disabled,recovery_lock
from backend.tests.test_native_accounts_postgres import TestAuthenticator,b64


class OperatorProvisioningTests(unittest.TestCase):
    def setUp(self):
        self.owner,self.device=uuid.uuid4(),uuid.uuid4()
        self.devkey=ec.generate_private_key(ec.SECP256R1())
        self.der=self.devkey.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
        self.origin='android:apk-key-hash:'+b64(secrets.token_bytes(32))
        self.bundle=prepare_registration(self.owner,self.device,self.der,self.origin,1,consumer_rp='mobster.online',consumer_origins=('https://mobster.online',))
        self.passkey=TestAuthenticator(origin=self.origin)
        self.passkey.rp='admin.mobster.online'
        self.credential=json.dumps(self.passkey.response({'publicKey':self.bundle.public_key},True),separators=(',',':'))
        self.signature=self.devkey.sign(enrollment_message(self.bundle,self.credential),ec.ECDSA(hashes.SHA256()))

    def test_real_native_registration_and_device_proof(self):
        verified=verify_registration_bundle(self.bundle,self.credential,self.signature)
        self.assertIsNotNone(verified)
        self.assertEqual(verified.credential_id,self.passkey.id)
        self.assertEqual(verified.sign_count,1)
        self.assertNotIn(self.bundle.challenge,repr(verified))
        for changed in (replace(self.bundle,device_id=uuid.uuid4()),replace(self.bundle,account_id=uuid.uuid4()),replace(self.bundle,generation=2)):
            self.assertIsNone(verify_registration_bundle(changed,self.credential,self.signature))
        self.assertIsNone(verify_registration_bundle(self.bundle,self.credential+' ',self.signature))
        self.assertIsNone(verify_registration_bundle(self.bundle,self.credential,self.signature,now=self.bundle.expires_at))

    def test_wrong_rp_origin_and_key(self):
        self.passkey.origin='https://mobster.online'
        wrong=json.dumps(self.passkey.response({'publicKey':self.bundle.public_key},True))
        signature=self.devkey.sign(enrollment_message(self.bundle,wrong),ec.ECDSA(hashes.SHA256()))
        self.assertIsNone(verify_registration_bundle(self.bundle,wrong,signature))
        with self.assertRaises(ValueError):
            prepare_registration(self.owner,self.device,self.der,self.origin,1,consumer_rp='admin.mobster.online',consumer_origins=())
        with self.assertRaises(ValueError):
            prepare_registration(self.owner,self.device,self.der,self.origin,1,consumer_rp='mobster.online',consumer_origins=(self.origin,))

    def test_non_owner_runtime_cannot_provision_or_recover(self):
        db=MagicMock();db.autocommit=False;cursor=db.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value=(False,)
        verified=verify_registration_bundle(self.bundle,self.credential,self.signature)
        seed,_=authenticator_setup()
        with self.assertRaises(PermissionError):
            provision_disabled(db,verified,Mock(),seed,'123456','synthetic')
        with self.assertRaises(PermissionError):
            recovery_lock(db,self.owner,'synthetic')
        self.assertEqual(cursor.execute.call_count,2)
