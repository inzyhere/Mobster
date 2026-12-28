package com.inzyhere.universalvideoextractor

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationManagerCompat
import androidx.work.WorkManager
import java.util.UUID

class DownloadActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val id = runCatching { UUID.fromString(intent.getStringExtra(EXTRA_WORK_ID)) }.getOrNull() ?: return
        val pending = goAsync()
        Thread {
            try {
                val work = WorkManager.getInstance(context).getWorkInfoById(id).get() ?: return@Thread
                val path = DownloadTaskManager.dataFor(work, context).getString(DownloadWorker.KEY_JOB_DIR)
                    ?: return@Thread
                val job = DownloadTaskManager.ownedJobDirectory(context, path) ?: return@Thread
                if (DownloadTaskManager.isHidden(context, id)) return@Thread
                when (intent.action) {
                    ACTION_PAUSE -> DownloadTaskManager.controlNow(context, work, "pause")
                    ACTION_RESUME -> DownloadTaskManager.resumeNow(context, work)
                    ACTION_CANCEL -> DownloadTaskManager.controlNow(context, work, "cancel")
                }
            } catch (error: Exception) {
                android.util.Log.w("MobsterDownload", "Could not apply download action", error)
            } finally {
                pending.finish()
            }
        }.start()
    }

    companion object {
        const val ACTION_PAUSE = "com.inzyhere.mobster.DOWNLOAD_PAUSE"
        const val ACTION_RESUME = "com.inzyhere.mobster.DOWNLOAD_RESUME"
        const val ACTION_CANCEL = "com.inzyhere.mobster.DOWNLOAD_CANCEL"
        const val EXTRA_WORK_ID = "work_id"
        internal fun downloadScreenIntent(context: Context, workId: UUID): PendingIntent =
            PendingIntent.getActivity(context, workId.hashCode() xor 0x10000000,
                Intent(context, MainActivity::class.java).apply {
                    flags = Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
                    putExtra(MainActivity.EXTRA_OPEN_TAB, 3)
                }, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)

        fun pausedNotificationId(jobDir: String): Int = jobDir.hashCode() xor Int.MIN_VALUE
        fun clearNotifications(context: Context, id: UUID, jobDir: String) {
            val manager = NotificationManagerCompat.from(context)
            manager.cancel(id.hashCode())
            manager.cancel(pausedNotificationId(jobDir))
            manager.cancel(id.hashCode() xor Int.MIN_VALUE)
            manager.cancel(id.hashCode() xor 0x40000000)
        }
    }
}
