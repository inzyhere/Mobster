import base64
import unittest

from mobster.passkey_config import (
    android_fingerprints, android_origin, assetlinks_payload, configured_passkey_service, related_origins_payload,
)


class PasskeyConfigTests(unittest.TestCase):
    def setUp(self):
        self.fingerprint = ":".join(f"{value:02X}" for value in range(32))
        self.env = {
            "MOBSTER_WEBAUTHN_RP_ID": "accounts.example.org",
            "MOBSTER_WEBAUTHN_RP_NAME": "Mobster",
            "MOBSTER_ANDROID_CERT_SHA256": self.fingerprint,
        }

    def test_cert_and_assetlinks_use_same_android_origin(self):
        service = configured_passkey_service(self.env)
        fingerprint = assetlinks_payload(self.env)[0]["target"]["sha256_cert_fingerprints"][0]
        expected = "android:apk-key-hash:" + base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")
        self.assertEqual(service.expected_origins, (expected,))
        self.assertEqual(android_origin(fingerprint), expected)

    def test_normalizes_and_deduplicates_fingerprints(self):
        self.assertEqual(android_fingerprints(self.fingerprint.lower() + ", " + self.fingerprint), (self.fingerprint,))

    def test_invalid_certificate_fails_closed(self):
        self.env["MOBSTER_ANDROID_CERT_SHA256"] += ",invalid"
        with self.assertRaises(ValueError):
            configured_passkey_service(self.env)
        with self.assertRaises(ValueError):
            assetlinks_payload(self.env)

    def test_explicit_web_origin_can_be_combined_with_android(self):
        self.env["MOBSTER_WEBAUTHN_ORIGINS"] = '["https://accounts.example.org"]'
        self.assertEqual(set(configured_passkey_service(self.env).expected_origins),
                         {"https://accounts.example.org", android_origin(self.fingerprint)})

    def test_no_configuration_disables_passkeys(self):
        self.assertIsNone(configured_passkey_service({}))
        self.assertIsNone(assetlinks_payload({}))

    def test_incomplete_rp_configuration_is_rejected(self):
        self.env.pop("MOBSTER_WEBAUTHN_RP_ID")
        with self.assertRaises(ValueError):
            configured_passkey_service(self.env)

    def test_web_only_configuration_remains_supported(self):
        self.env.pop("MOBSTER_ANDROID_CERT_SHA256")
        self.env["MOBSTER_WEBAUTHN_ORIGINS"] = '["https://accounts.example.org"]'
        self.assertEqual(configured_passkey_service(self.env).expected_origins, ("https://accounts.example.org",))

    def test_untrusted_web_origin_is_rejected(self):
        self.env["MOBSTER_WEBAUTHN_ORIGINS"] = '["https://other.example.net"]'
        with self.assertRaises(ValueError):
            configured_passkey_service(self.env)

    def test_raw_android_origin_cannot_bypass_assetlinks_fingerprints(self):
        self.env["MOBSTER_WEBAUTHN_ORIGINS"] = '["' + android_origin(self.fingerprint) + '"]'
        self.env.pop("MOBSTER_ANDROID_CERT_SHA256")
        with self.assertRaises(ValueError):
            configured_passkey_service(self.env)


    def test_canonical_and_legacy_android_certificates_are_separately_associated(self):
        new_cert = ":".join(("56",) * 32)
        self.env["MOBSTER_ANDROID_ONLINE_CERT_SHA256"] = new_cert
        payload = {entry["target"]["package_name"]: entry["target"]["sha256_cert_fingerprints"]
                   for entry in assetlinks_payload(self.env)}
        self.assertEqual(payload, {
            "com.inzyhere.universalvideoextractor": [self.fingerprint],
            "online.mobster": [new_cert],
        })
        self.assertEqual(set(configured_passkey_service(self.env).expected_origins),
                         {android_origin(self.fingerprint), android_origin(new_cert)})

    def test_new_package_alone_is_valid_and_does_not_authorize_legacy_package(self):
        self.env.pop("MOBSTER_ANDROID_CERT_SHA256")
        self.env["MOBSTER_ANDROID_ONLINE_CERT_SHA256"] = self.fingerprint
        payload = assetlinks_payload(self.env)
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]["target"]["package_name"], "online.mobster")
        self.assertEqual(configured_passkey_service(self.env).expected_origins,
                         (android_origin(self.fingerprint),))

    def test_invalid_new_package_fingerprint_fails_closed(self):
        self.env["MOBSTER_ANDROID_ONLINE_CERT_SHA256"] = "invalid"
        with self.assertRaises(ValueError):
            configured_passkey_service(self.env)
        with self.assertRaises(ValueError):
            assetlinks_payload(self.env)

    def test_passkey_association_requires_both_official_relations_for_each_package(self):
        self.env["MOBSTER_ANDROID_ONLINE_CERT_SHA256"] = ":".join(("56",) * 32)
        statements = assetlinks_payload(self.env)
        self.assertEqual(len(statements), 2)
        for statement in statements:
            self.assertEqual(set(statement["relation"]), {
                "delegate_permission/common.handle_all_urls",
                "delegate_permission/common.get_login_creds",
            })

    def test_related_origins_are_opt_in_and_share_exact_server_allowlist(self):
        self.assertIsNone(related_origins_payload(configured_passkey_service(self.env)))
        self.env["MOBSTER_WEBAUTHN_RELATED_ORIGINS"] = '["https://mobster.online","https://m.mobster.online"]'
        service = configured_passkey_service(self.env)
        self.assertEqual(service.rp_id, "accounts.example.org")
        self.assertEqual(set(service.expected_origins), {
            "https://mobster.online", "https://m.mobster.online", android_origin(self.fingerprint),
        })
        self.assertEqual(related_origins_payload(service), {
            "origins": ["https://m.mobster.online", "https://mobster.online"],
        })
        self.assertEqual(assetlinks_payload(self.env)[0]["target"]["sha256_cert_fingerprints"], [self.fingerprint])

    def test_related_origins_refuse_other_domains_or_noncanonical_origins(self):
        for invalid in ['"https://mobster.online"', '["https://evil.example"]',
                        '["http://mobster.online"]', '["https://mobster.online.evil.example"]',
                        '["https://mobster.online/path"]', '["https://mobster.online:8443"]',
                        '["https://mobster.online/"]', '[null]']:
            with self.subTest(invalid=invalid):
                self.env["MOBSTER_WEBAUTHN_RELATED_ORIGINS"] = invalid
                with self.assertRaises(ValueError):
                    configured_passkey_service(self.env)

    def test_existing_origin_config_cannot_grant_new_related_domain(self):
        self.env["MOBSTER_WEBAUTHN_ORIGINS"] = '["https://mobster.online"]'
        with self.assertRaises(ValueError):
            configured_passkey_service(self.env)
