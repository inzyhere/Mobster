package com.inzyhere.universalvideoextractor

import android.app.job.JobScheduler
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.os.Build
import androidx.annotation.RequiresApi

/**
 * Android 14+ user-initiated data transfer job for long-running BitTorrent
 * transfers. Unlike a dataSync foreground service, this job type is intended
 * for user-started long transfers and is not subject to the dataSync FGS
 * six-hour budget. The system may still stop jobs under health/quota pressure.
 */
@RequiresApi(Build.VERSION_CODES.UPSIDE_DOWN_CAKE)
class MobsterTorrentTransferJobService : JobService() {

    override fun onStartJob(params: JobParameters): Boolean {
        createNotificationChannel()
        val notification = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle("Mobster torrent transfers")
            .setContentText("Peer-to-peer transfers are running")
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .build()
        setNotification(
            params,
            NOTIFICATION_ID,
            notification,
            JobService.JOB_END_NOTIFICATION_POLICY_DETACH
        )
        MobsterTorrentEngine.startEngine(applicationContext)
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean {
        // The engine serializes fast-resume persistence before destroying the session.
        MobsterTorrentEngine.stopEngine()
        return true
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            getSystemService(NotificationManager::class.java).createNotificationChannel(
                NotificationChannel(
                    CHANNEL_ID,
                    "Torrent transfers",
                    NotificationManager.IMPORTANCE_LOW
                ).apply {
                    description = "Shows user-initiated BitTorrent transfers"
                    setShowBadge(false)
                }
            )
        }
    }

    companion object {
        const val JOB_ID = 4208
        private const val CHANNEL_ID = "mobster_torrent_uidt"
        private const val NOTIFICATION_ID = 4208

        @RequiresApi(Build.VERSION_CODES.UPSIDE_DOWN_CAKE)
        fun schedule(context: Context): Boolean {
            val scheduler = context.getSystemService(JobScheduler::class.java) ?: return false
            if (scheduler.getPendingJob(JOB_ID) != null) return true
            val info = JobInfo.Builder(
                JOB_ID,
                ComponentName(context, MobsterTorrentTransferJobService::class.java)
            )
                .setUserInitiated(true)
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .build()
            return scheduler.schedule(info) == JobScheduler.RESULT_SUCCESS
        }

        @RequiresApi(Build.VERSION_CODES.UPSIDE_DOWN_CAKE)
        fun cancel(context: Context) {
            context.getSystemService(JobScheduler::class.java)?.cancel(JOB_ID)
        }
    }
}
