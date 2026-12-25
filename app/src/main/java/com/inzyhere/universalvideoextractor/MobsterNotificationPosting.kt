package com.inzyhere.universalvideoextractor

import android.Manifest
import android.app.Notification
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat

/** Optional notification posting must never fail the underlying playback/download work. */
internal fun postMobsterNotification(context: Context, id: Int, notification: Notification, tag: String? = null): Boolean {
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
    ) return false
    val manager = NotificationManagerCompat.from(context)
    if (!manager.areNotificationsEnabled()) return false
    return try {
        manager.notify(tag, id, notification)
        true
    } catch (_: SecurityException) {
        // Permission or notification settings can change after the check.
        false
    }
}
