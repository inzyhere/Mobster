"""Verify real signed WebAuthn assertions, independent of a database/browser."""
import base64
import hashlib
import json
import secrets
import unittest
import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn import verify_authentication_response
from webauthn.helpers.exceptions import InvalidAuthenticationResponse
from mobster.passkey_config import configured_passkey_service

def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()

class RelatedOriginAssertionTests(unittest.TestCase):
    def setUp(self):
        self.service=configured_passkey_service({
            "MOBSTER_WEBAUTHN_RP_ID":"accounts.example.org",
            "MOBSTER_WEBAUTHN_RP_NAME":"Mobster",
            "MOBSTER_WEBAUTHN_ORIGINS":'["https://accounts.example.org"]',
            "MOBSTER_WEBAUTHN_RELATED_ORIGINS":'["https://mobster.online","https://m.mobster.online"]',
        })
        self.key=ec.generate_private_key(ec.SECP256R1())
        point=self.key.public_key().public_numbers()
        self.cose=cbor2.dumps({1:2,3:-7,-1:1,-2:point.x.to_bytes(32,'big'),-3:point.y.to_bytes(32,'big')})
        self.challenge=secrets.token_bytes(32)
        self.credential_id=secrets.token_bytes(32)

    def verify(self, origin, rp=None):
        client=json.dumps({"type":"webauthn.get","origin":origin,"challenge":b64(self.challenge)}).encode()
        auth=hashlib.sha256((rp or self.service.rp_id).encode()).digest()+bytes([5])+(1).to_bytes(4,'big')
        signature=self.key.sign(auth+hashlib.sha256(client).digest(),ec.ECDSA(hashes.SHA256()))
        credential={"id":b64(self.credential_id),"rawId":b64(self.credential_id),"type":"public-key",
            "response":{"clientDataJSON":b64(client),"authenticatorData":b64(auth),"signature":b64(signature)}}
        return verify_authentication_response(credential=credential,expected_challenge=self.challenge,
            expected_origin=list(self.service.expected_origins),expected_rp_id=self.service.rp_id,
            credential_public_key=self.cose,credential_current_sign_count=0,require_user_verification=True)

    def test_actual_assertion_accepts_both_web_origins_and_original_rp(self):
        for origin in ("https://mobster.online","https://m.mobster.online","https://accounts.example.org"):
            with self.subTest(origin=origin):self.assertEqual(self.verify(origin).credential_id,self.credential_id)

    def test_unlisted_origin_rejected_even_with_valid_signature(self):
        with self.assertRaises(InvalidAuthenticationResponse):
            self.verify("https://mobster.online.evil.example")

    def test_rp_id_never_changes(self):
        with self.assertRaises(InvalidAuthenticationResponse):
            self.verify("https://mobster.online",rp="mobster.online")
