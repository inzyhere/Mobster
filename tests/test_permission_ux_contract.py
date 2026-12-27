"""Source guardrails for optional Android access; not an OEM device-grant test."""
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
KOTLIN = ROOT / "app/src/main/java/com/inzyhere/universalvideoextractor"
NS = "{http://schemas.android.com/apk/res/android}"


class PermissionUxContract(unittest.TestCase):
    def text(self, name):
        return (KOTLIN / name).read_text()

    def test_no_app_side_restricted_setting_grant(self):
        policy = self.text("MobsterPermissionPolicy.kt")
        for forbidden in ("Settings.Secure.putString", "WRITE_SECURE_SETTINGS",
                          "MANAGE_APP_OPS_MODES", "adb shell", "setComponentEnabledSetting"):
            self.assertNotIn(forbidden, policy)
        self.assertIn("Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS", policy)
        self.assertIn("Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS", policy)
        self.assertIn("cannot remove that security restriction", policy)

    def test_optional_setup_and_settings_reread_actual_grant_on_resume(self):
        for name in ("PermissionSetupWizard.kt", "VidzapScreens.kt"):
            source = self.text(name)
            self.assertIn("Lifecycle.Event.ON_RESUME", source)
            self.assertIn("MobsterPermissionPolicy.automaticDetectionEnabled(", source)
            self.assertIn("MobsterPermissionPolicy.allowAfterSettings(", source)
            self.assertIn("MobsterPermissionPolicy.SHARE_FALLBACK", source)
            self.assertIn("Settings.ACTION_ACCESSIBILITY_SETTINGS", source)
            self.assertIn('putBoolean("auto_detect", false)', source)

    def test_notification_requests_use_runtime_policy(self):
        for name in ("PermissionSetupWizard.kt", "VidzapScreens.kt"):
            source = self.text(name)
            self.assertIn("ActivityResultContracts.RequestPermission()", source)
            self.assertIn("notificationRequiresRuntimePrompt", source)
            self.assertIn("recordNotificationPrompt", source)
            self.assertIn("notificationSettings(context)", source)

    def test_share_handoff_is_independent_of_optional_special_access(self):
        manifest = ET.parse(ROOT / "app/src/main/AndroidManifest.xml")
        main = next(a for a in manifest.findall("./application/activity")
                    if a.get(NS + "name", "").endswith("MainActivity"))
        actions = {a.get(NS + "name") for a in main.findall("./intent-filter/action")}
        self.assertIn("android.intent.action.SEND", actions)
        self.assertIn("android.intent.action.VIEW", actions)
        source = self.text("MainActivity.kt")
        a = source.index("private fun createSharedLinkIntent(")
        b = source.index("\n    private var clipboardManager", a)
        handoff = source[a:b]
        self.assertIn("SearchActivity.EXTRA_ANALYZE_URL", handoff)
        self.assertNotIn("auto_detect", handoff)
        self.assertNotIn("hasAccessibility", handoff)

    def test_system_owns_accessibility_binding(self):
        manifest = ET.parse(ROOT / "app/src/main/AndroidManifest.xml")
        service = next(a for a in manifest.findall("./application/service")
                       if a.get(NS + "name", "").endswith("MediaAccessibilityService"))
        self.assertEqual(service.get(NS + "permission"), "android.permission.BIND_ACCESSIBILITY_SERVICE")
        self.assertIn("Share → Mobster", self.text("MobsterPermissionPolicy.kt"))


if __name__ == "__main__":
    unittest.main()
