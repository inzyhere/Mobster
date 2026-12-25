package com.inzyhere.universalvideoextractor

import android.Manifest
import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import androidx.core.app.NotificationCompat
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33], application = Application::class)
class MobsterNotificationPostingTest {
    @Test fun deniedPermissionDoesNotPost() {
        val context = RuntimeEnvironment.getApplication()
        shadowOf(context).denyPermissions(Manifest.permission.POST_NOTIFICATIONS)
        val notice = NotificationCompat.Builder(context, "mobster_test").setSmallIcon(android.R.drawable.stat_notify_chat).build()
        assertFalse(postMobsterNotification(context, 621, notice))
    }

    @Test fun permissionGrantedAllowsNotification() {
        val context = RuntimeEnvironment.getApplication()
        shadowOf(context).grantPermissions(Manifest.permission.POST_NOTIFICATIONS)
        val manager = requireNotNull(context.getSystemService(NotificationManager::class.java))
        manager.createNotificationChannel(NotificationChannel("mobster_test", "Test notifications", NotificationManager.IMPORTANCE_DEFAULT))
        shadowOf(manager).setNotificationsEnabled(true)
        val notice = NotificationCompat.Builder(context, "mobster_test").setSmallIcon(android.R.drawable.stat_notify_chat).build()
        assertTrue(postMobsterNotification(context, 622, notice))
    }
}
