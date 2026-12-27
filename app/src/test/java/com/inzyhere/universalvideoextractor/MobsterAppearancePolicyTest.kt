package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterAppearancePolicyTest {
    @Test fun explicitThemeAlwaysWinsSystemAndLegacy() {
        assertEquals("dark", MobsterAppearancePolicy.mode("dark", false))
        assertTrue(MobsterAppearancePolicy.isDark("dark", false))
        assertEquals("light", MobsterAppearancePolicy.mode("light", true))
        assertFalse(MobsterAppearancePolicy.isDark("light", true))
        assertEquals("system", MobsterAppearancePolicy.mode("system", true))
        assertFalse(MobsterAppearancePolicy.isDark("system", false))
        assertTrue(MobsterAppearancePolicy.isDark("system", true))
    }

    @Test fun oldPreferenceMigratesAndInvalidModesFailToValidDefault() {
        assertEquals("dark", MobsterAppearancePolicy.mode(null, true))
        assertEquals("light", MobsterAppearancePolicy.mode("unknown", false))
        assertEquals("system", MobsterAppearancePolicy.mode("unknown", null))
        assertEquals("system", MobsterAppearancePolicy.mode(null, null))
    }
}
