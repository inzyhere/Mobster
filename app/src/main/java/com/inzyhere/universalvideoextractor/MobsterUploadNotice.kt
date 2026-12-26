package com.inzyhere.universalvideoextractor

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat

internal object MobsterUploadNotice {
    const val CHANNEL = "mobster_upload_activity"
    private const val ID = 8312
    private const val TAG = "native_upload"
    fun publish(context:Context,owner:String,progress:Float?,status:String,complete:Boolean=false) {
        if(MobsterSession.accountId.value!=owner) return
        val manager=context.getSystemService(NotificationManager::class.java) ?: return
        manager.createNotificationChannel(NotificationChannel(CHANNEL,"Mobster uploads",NotificationManager.IMPORTANCE_LOW))
        val pending=PendingIntent.getActivity(context,ID,
            Intent(context,MainActivity::class.java).apply {
                flags=Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
                putExtra(MainActivity.EXTRA_OPEN_TAB,14)
            },PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val notice=NotificationCompat.Builder(context,CHANNEL)
            .setSmallIcon(R.drawable.ic_mobster_notification)
            .setContentTitle("Mobster uploads").setContentText(status)
            .setContentIntent(pending).setOnlyAlertOnce(true)
            .setOngoing(!complete).setAutoCancel(complete)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .apply { if(!complete) setProgress(100,((progress ?: 0f)*100).toInt().coerceIn(0,100),progress==null) }
            .build()
        postMobsterNotification(context,ID,notice,TAG)
    }
    fun cancel(context:Context) {
        context.getSystemService(NotificationManager::class.java)?.cancel(TAG,ID)
    }
}
