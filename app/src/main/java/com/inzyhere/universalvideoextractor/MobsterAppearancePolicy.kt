package com.inzyhere.universalvideoextractor

/** Resolve the same persisted appearance in every Mobster destination. */
internal object MobsterAppearancePolicy {
    fun mode(stored: String?, legacyDark: Boolean?): String =
        stored?.takeIf { it in setOf("system", "light", "dark") }
            ?: legacyDark?.let { if (it) "dark" else "light" }
            ?: "system"

    fun isDark(mode: String, systemDark: Boolean): Boolean = when (mode) {
        "dark" -> true
        "light" -> false
        else -> systemDark
    }
}
