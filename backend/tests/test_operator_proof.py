import secrets
import unittest
import uuid

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from mobster.operator_proof import proof_message, request_context, verify_device_proof


class OperatorProofTests(unittest.TestCase):
    def setUp(self):
        self.key=ec.generate_private_key(ec.SECP256R1())
        self.pub=self.der(self.key.public_key())
        self.args=dict(account_id=uuid.uuid4(), generation=1, device_id=uuid.uuid4(),
                       kind='request', challenge=secrets.token_urlsafe(32),
                       context_sha256=request_context('POST', b'/operator/cases/1?rev=4', b'{"hold":true}'),
                       session_id=uuid.uuid4())
        self.signature=self.key.sign(proof_message(**self.args),ec.ECDSA(hashes.SHA256()))

    @staticmethod
    def der(key):
        return key.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)

    def test_device_proof_and_separate_contexts(self):
        self.assertTrue(verify_device_proof(self.pub,self.signature,**self.args))
        for name,value in [('account_id',uuid.uuid4()),('generation',2),('device_id',uuid.uuid4()),
                           ('kind','refresh'),('challenge',secrets.token_urlsafe(32)),('session_id',uuid.uuid4()),
                           ('context_sha256',request_context('POST',b'/operator/cases/1?rev=5',b'{"hold":true}')),
                           ('context_sha256',request_context('POST',b'/operator/cases/1?rev=4',b'{"hold":false}')),
                           ('context_sha256',request_context('DELETE',b'/operator/cases/1?rev=4',b'{"hold":true}'))]:
            with self.subTest(name=name):
                self.assertFalse(verify_device_proof(self.pub,self.signature,**(self.args|{name:value})))

    def test_wrong_key_and_encodings(self):
        for key in (ec.generate_private_key(ec.SECP256R1()),ec.generate_private_key(ec.SECP384R1()),ed25519.Ed25519PrivateKey.generate()):
            self.assertFalse(verify_device_proof(self.der(key.public_key()), self.signature, **self.args))
        self.assertFalse(verify_device_proof(self.pub+b'\0',self.signature,**self.args))
        self.assertFalse(verify_device_proof(self.pub,b'x'*100,**self.args))
        self.assertFalse(verify_device_proof(self.pub,self.signature,**(self.args|{'kind':'login'})))

    def test_target_exact_and_no_ambiguous_target(self):
        self.assertNotEqual(request_context('GET',b'/operator/a%2Fb',b''),request_context('GET',b'/operator/a/b',b''))
        for path in (b'//evil',b'/x#fragment',b'/x\n',b'/x\\y',b'/x y',b'http://evil'):
            with self.assertRaises(ValueError): request_context('GET',path,b'')

    def test_login_requires_no_session(self):
        args=self.args|{'kind':'login','session_id':None}
        sig=self.key.sign(proof_message(**args),ec.ECDSA(hashes.SHA256()))
        self.assertTrue(verify_device_proof(self.pub,sig,**args))
        self.assertFalse(verify_device_proof(self.pub,sig,**self.args))
