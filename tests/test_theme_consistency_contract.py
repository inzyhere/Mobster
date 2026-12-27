from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]/"app/src/main/java/com/inzyhere/universalvideoextractor"

class ThemeConsistencyContract(unittest.TestCase):
    def test_secondary_activities_use_opaque_theme_root_and_live_preference(self):
        theme=(ROOT/"VidzapTheme.kt").read_text()
        profile=(ROOT/"MobsterPublicProfileActivity.kt").read_text()
        self.assertIn("MobsterAppTheme {",profile)
        self.assertIn("opaqueWindow: Boolean = true",theme)
        self.assertIn("if (opaqueWindow) Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background))",theme)
        self.assertIn("window?.setBackgroundDrawable(ColorDrawable(background.toArgb()))",theme)
        self.assertIn("preferences.registerOnSharedPreferenceChangeListener(listener)",theme)
        self.assertIn("preferences.unregisterOnSharedPreferenceChangeListener(listener)",theme)
        self.assertIn("isAppearanceLightStatusBars = !darkMode",theme)

    def test_main_uses_same_policy_and_watch_overlay_stays_transparent(self):
        main=(ROOT/"MainActivity.kt").read_text()
        overlay=(ROOT/"VideoPresentation.kt").read_text()
        self.assertIn("MobsterAppearancePolicy.mode(",main)
        self.assertIn("MobsterAppearancePolicy.isDark(themeMode, systemDarkMode)",main)
        self.assertIn("Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background))",main)
        self.assertIn("MobsterAppTheme(opaqueWindow = false)",overlay)
