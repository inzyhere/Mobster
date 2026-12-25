"""Build gate tests for actual APK identity vs Digital Asset Links."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    "verify_passkey_apk", Path(__file__).resolve().parents[2] / "scripts/verify-passkey-apk.py"
)
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


class PasskeyApkVerifierTests(unittest.TestCase):
    def setUp(self):
        self.package = "online.mobster"
        self.good = verifier.normalized("12" * 32)
        self.other = verifier.normalized("34" * 32)
        self.association = [{
            "relation": sorted(verifier.REQUIRED_RELATIONS),
            "target": {
                "namespace": "android_app",
                "package_name": self.package,
                "sha256_cert_fingerprints": [self.good],
            }
        }]

    def test_actual_certificate_and_package_match(self):
        self.assertEqual(verifier.signer_fingerprints("Signer #1 certificate SHA-256 digest: " + "12" * 32), {self.good})
        self.assertEqual(verifier.signer_fingerprints("V2 Signer: certificate SHA-256 digest: " + "12" * 32), {self.good})
        self.assertEqual(verifier.package_name("package: name='" + self.package + "' versionCode='1'"), self.package)
        self.assertTrue(verifier.association_matches(self.association, self.package, {self.good}))

    def test_unlisted_certificate_package_and_relation_rejected(self):
        self.assertFalse(verifier.association_matches(self.association, self.package, {self.other}))
        self.assertFalse(verifier.association_matches(self.association, self.package + ".debug", {self.good}))
        for relation in verifier.REQUIRED_RELATIONS:
            self.association[0]["relation"] = [relation]
            self.assertFalse(verifier.association_matches(self.association, self.package, {self.good}))

    def test_all_signers_must_be_authorized(self):
        self.assertFalse(verifier.association_matches(self.association, self.package, {self.good, self.other}))
        self.association[0]["target"]["sha256_cert_fingerprints"].append(self.other)
        self.assertTrue(verifier.association_matches(self.association, self.package, {self.good, self.other}))

    def test_invalid_documents_and_signatures_fail(self):
        for payload in (None, {}, [], [None], [{"relation": None}]):
            self.assertFalse(verifier.association_matches(payload, self.package, {self.good}))
        with self.assertRaises(ValueError):
            verifier.signer_fingerprints("Signer #1 certificate SHA-1 digest: abc")
        with self.assertRaises(ValueError):
            verifier.fetch_association("https://example.org/")

    def test_use_actual_compiled_rp_not_default_hostname(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "BuildConfig.java"
            p.write_text('public static final String MOBSTER_ACCOUNT_API_URL = "https://api.example.org";\n'
                         'public static final String MOBSTER_PASSKEY_RP_ID = "login.example.org";')
            self.assertEqual(verifier.compiled_config(p), ("https://api.example.org", "login.example.org"))
