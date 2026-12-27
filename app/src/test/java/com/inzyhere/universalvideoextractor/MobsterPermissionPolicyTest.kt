package com.inzyhere.universalvideoextractor

import android.content.ComponentName
import android.content.Context
import android.provider.Settings
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33])
class MobsterPermissionPolicyTest {
    private val context: Context get() = RuntimeEnvironment.getApplication()

    @Test fun autoDetectionRequiresActualPermissionDisclosureAndUserChoice() {
        for (grant in listOf(false, true)) for (consent in listOf(false, true)) for (choice in listOf(false, true)) {
            assertEquals(grant && consent && choice,
                MobsterPermissionPolicy.automaticDetectionEnabled(grant, consent, choice))
        }
        assertFalse(MobsterPermissionPolicy.allowAfterSettings(false, true, true))
        assertFalse(MobsterPermissionPolicy.allowAfterSettings(true, true, false))
        assertTrue(MobsterPermissionPolicy.allowAfterSettings(true, true, true))
    }

    @Test fun exactEnabledAccessibilityComponentIsRecognized() {
        val own = ComponentName(context, MediaAccessibilityService::class.java)
        val setting = Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES
        Settings.Secure.putString(context.contentResolver, setting, "other.package/other.package.Service")
        assertFalse(MobsterPermissionPolicy.hasAccessibility(context))
        Settings.Secure.putString(context.contentResolver, setting, own.flattenToShortString())
        assertTrue(MobsterPermissionPolicy.hasAccessibility(context))
        Settings.Secure.putString(context.contentResolver, setting, "")
        assertFalse(MobsterPermissionPolicy.hasAccessibility(context))
    }

    @Test fun notificationPromptOnlyWhenRuntimeRequestIsAppropriate() {
        with(MobsterPermissionPolicy) {
            assertTrue(runtimeNotificationPrompt(33, false, false, false, false))
            assertTrue(runtimeNotificationPrompt(35, false, false, true, true))
            assertFalse(runtimeNotificationPrompt(33, false, false, true, false))
            assertFalse(runtimeNotificationPrompt(33, true, true, false, false))
            assertFalse(runtimeNotificationPrompt(33, false, true, false, true))
            assertFalse(runtimeNotificationPrompt(32, false, false, false, false))
        }
    }

    @Test fun settingsActionsAreOfficialAndScoped() {
        val app = MobsterPermissionPolicy.notificationSettings(context)
        assertEquals(Settings.ACTION_APP_NOTIFICATION_SETTINGS, app.action)
        assertEquals(context.packageName, app.getStringExtra(Settings.EXTRA_APP_PACKAGE))
        val detail = MobsterPermissionPolicy.mediaSessionSettings(context, 30)
        assertEquals(Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS, detail.action)
        assertEquals(ComponentName(context, MediaSessionCaptureService::class.java).flattenToString(),
            detail.getStringExtra(Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME))
        assertEquals(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS,
            MobsterPermissionPolicy.mediaSessionSettings(context, 29).action)
    }

    @Test fun copyExplainsRestrictionAndProvidesNoAccessAlternative() {
        assertTrue(MobsterPermissionPolicy.restrictedAccessNote(33).contains("cannot remove"))
        assertTrue(MobsterPermissionPolicy.restrictedAccessNote(29).contains("system Settings"))
        assertTrue(MobsterPermissionPolicy.SHARE_FALLBACK.contains("Share → Mobster"))
    }
}
