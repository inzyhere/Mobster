import os,secrets,tempfile,time,unittest,uuid
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from backend.tests.test_native_accounts_postgres import b64
from mobster.operator_cli import _read_private,_write_private,_load_bundle
from mobster.operator_provisioning import prepare_registration

class OperatorCliTests(unittest.TestCase):
    def test_protected_file_roundtrip_and_no_symlink_or_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'bundle.json'; link=Path(d)/'link'
            _write_private(path,{'public':'synthetic'})
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertEqual(_read_private(path),{'public':'synthetic'})
            with self.assertRaises(FileExistsError):_write_private(path,{})
            link.symlink_to(path)
            with self.assertRaises(OSError):_read_private(link)
            os.chmod(path,0o644)
            with self.assertRaises(ValueError):_read_private(path)

    def test_bundle_exact_subject_origin_and_challenge(self):
        owner,device=uuid.uuid4(),uuid.uuid4()
        origin='android:apk-key-hash:'+b64(secrets.token_bytes(32))
        public=ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
        bundle=prepare_registration(owner,device,public,origin,1,consumer_rp='mobster.online',consumer_origins=('https://mobster.online',))
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'bundle.json'
            _write_private(path,bundle.public_payload())
            self.assertEqual(_load_bundle(path,owner,origin),bundle)
            with self.assertRaises(ValueError):_load_bundle(path,uuid.uuid4(),origin)
            with self.assertRaises(ValueError):_load_bundle(path,owner,'other')
