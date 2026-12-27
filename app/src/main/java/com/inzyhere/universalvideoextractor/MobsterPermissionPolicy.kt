package com.inzyhere.universalvideoextractor

import android.Manifest
import android.app.Activity
import android.app.NotificationManager
import android.content.ComponentName
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.os.Build
import android.provider.Settings
import android.widget.Toast
import androidx.core.app.NotificationManagerCompat

/** Android grants special access; Mobster only reflects the user's real choice. */
internal object MobsterPermissionPolicy {
    const val SHARE_FALLBACK = "No special access needed: use Share → Mobster in another app, or copy a public media link and open Mobster."

    fun restrictedAccessNote(api: Int): String = if (api >= 33) {
        "On Android 13+, Android may restrict accessibility and notification access for downloaded apps. Mobster cannot remove that security restriction or grant these settings itself."
    } else {
        "Android requires you to enable special access yourself in system Settings. Mobster cannot grant it."
    }

    fun automaticDetectionEnabled(systemEnabled: Boolean, disclosed: Boolean, requested: Boolean): Boolean =
        systemEnabled && disclosed && requested

    /** No grant or disclosure means no enabled preference, even after a settings return. */
    fun allowAfterSettings(systemEnabled: Boolean, disclosed: Boolean, explicitlyRequested: Boolean): Boolean =
        automaticDetectionEnabled(systemEnabled, disclosed, explicitlyRequested)

    fun hasAccessibility(context: Context): Boolean {
        val expected = ComponentName(context, MediaAccessibilityService::class.java)
        return runCatching {
            Settings.Secure.getString(context.contentResolver,
                Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES).orEmpty()
                .split(':').any { ComponentName.unflattenFromString(it) == expected }
        }.getOrDefault(false)
    }

    fun hasMediaSessionAccess(context: Context): Boolean =
        runCatching {
            context.getSystemService(NotificationManager::class.java)
                ?.isNotificationListenerAccessGranted(ComponentName(context, MediaSessionCaptureService::class.java)) == true
        }.getOrDefault(false)

    fun hasNotifications(context: Context): Boolean =
        NotificationManagerCompat.from(context).areNotificationsEnabled()

    fun notificationSettings(context: Context) = Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
        .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)

    internal fun runtimeNotificationPrompt(
        api: Int, notificationsEnabled: Boolean, runtimeGranted: Boolean, requestedBefore: Boolean, rationale: Boolean
    ): Boolean = api >= 33 && !notificationsEnabled && !runtimeGranted && (!requestedBefore || rationale)

    private fun activity(context: Context): Activity? {
        var candidate = context
        while (candidate !is Activity && candidate is ContextWrapper) {
            val base = candidate.baseContext
            if (base === candidate) return null
            candidate = base
        }
        return candidate as? Activity
    }

    fun notificationRequiresRuntimePrompt(context: Context): Boolean {
        if (Build.VERSION.SDK_INT < 33) return false
        val activity = activity(context) ?: return false
        val requested = context.getSharedPreferences("mobster_notification_permission", Context.MODE_PRIVATE)
            .getBoolean("requested", false)
        // Android may suppress subsequent prompts after repeated denial. Route a
        // voluntarily tapped request to official settings instead of looping.
        return runtimeNotificationPrompt(Build.VERSION.SDK_INT, hasNotifications(context),
            activity.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) ==
                android.content.pm.PackageManager.PERMISSION_GRANTED, requested,
            activity.shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS))
    }

    fun recordNotificationPrompt(context: Context) {
        context.getSharedPreferences("mobster_notification_permission", Context.MODE_PRIVATE)
            .edit().putBoolean("requested", true).apply()
    }

    fun mediaSessionSettings(context: Context, api: Int = Build.VERSION.SDK_INT): Intent =
        if (api >= 30) Intent(Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS)
            .putExtra(Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME,
                ComponentName(context, MediaSessionCaptureService::class.java).flattenToString())
        else Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)

    fun openMediaSessionSettings(context: Context, launch: (Intent) -> Unit = { context.startActivity(it) }) {
        // Some OEMs only implement the general documented settings action.
        val preferred = mediaSessionSettings(context)
        if (runCatching { launch(preferred) }.isFailure) {
            if (preferred.action != Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
                openSettings(context, Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS), launch)
            else showSettingsUnavailable(context)
        }
    }

    fun openSettings(context: Context, intent: Intent, launch: (Intent) -> Unit = { context.startActivity(it) }): Boolean =
        runCatching { launch(intent) }.onFailure { showSettingsUnavailable(context) }.isSuccess

    private fun showSettingsUnavailable(context: Context) {
        Toast.makeText(context, "Android Settings could not be opened. You can continue without this optional access.", Toast.LENGTH_LONG).show()
    }
}
