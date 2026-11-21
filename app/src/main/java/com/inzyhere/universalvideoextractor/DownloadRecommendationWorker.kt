package com.inzyhere.universalvideoextractor

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import java.net.URL
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Worker
import androidx.work.WorkerParameters
import androidx.work.WorkManager
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import org.json.JSONArray
import org.json.JSONObject

/**
 * Suggests one offline download at a time using local feed engagement.
 * It never starts a download automatically and never uploads viewing history.
 */
class DownloadRecommendationWorker(
    context: Context,
    params: WorkerParameters
) : Worker(context, params) {

    private data class Candidate(
        val url: String,
        var title: String,
        var platform: String,
        var score: Int = 0,
        var lastEngagedAt: Long = 0L,
        var reason: String = "",
        var thumbnail: String = ""
    )

    override fun doWork(): Result {
        val settings = applicationContext.getSharedPreferences("vidzap_settings", Context.MODE_PRIVATE)
        if (!settings.getBoolean(KEY_ENABLED, true)) return Result.success()
        if (!NotificationManagerCompat.from(applicationContext).areNotificationsEnabled()) {
            return Result.success()
        }
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(applicationContext, Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) return Result.success()

        val now = System.currentTimeMillis()
        val state = applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        if (now - state.getLong(KEY_LAST_SENT_AT, 0L) < COOLDOWN_MS) return Result.success()

        val events = runCatching {
            JSONArray(applicationContext.getSharedPreferences("mobster_engagement", Context.MODE_PRIVATE)
                .getString("events", "[]"))
        }.getOrElse { JSONArray() }
        val candidates = linkedMapOf<String, Candidate>()
        val blockedAt = linkedMapOf<String, Long>()

        for (index in 0 until events.length()) {
            val event = events.optJSONObject(index) ?: continue
            val url = event.optString("url").trim()
            if (!url.startsWith("https://") && !url.startsWith("http://")) continue
            val type = event.optString("type")
            val at = event.optLong("at", 0L)
            if (at <= 0L || now - at > MAX_EVENT_AGE_MS) continue
            if (type in setOf("dislike", "not_interested", "swipe_away")) {
                blockedAt[url] = at
                continue
            }
            if (type in setOf("undislike", "undo_not_interested")) {
                blockedAt.remove(url)
                continue
            }
            val points = when (type) {
                "save" -> 5
                "unsave" -> -5
                "watch_complete" -> 4
                "replay" -> 2
                "like" -> 1
                "unlike" -> -1
                "watch_duration" -> {
                    val watched = event.optLong("value", 0L)
                    val duration = event.optLong("duration", 0L)
                    when {
                        watched >= 45L && duration > 0L && watched.toDouble() / duration >= 0.65 -> 4
                        watched >= 90L -> 3
                        watched >= 30L -> 2
                        else -> 0
                    }
                }
                else -> 0
            }
            if (points == 0) continue
            val candidate = candidates.getOrPut(url) {
                Candidate(url, event.optString("title").ifBlank { "A video you watched" },
                    event.optString("platform"))
            }
            candidate.score += points
            if (blockedAt[url]?.let { at > it } == true) blockedAt.remove(url)
            if (points > 0 && at >= candidate.lastEngagedAt) {
                candidate.lastEngagedAt = at
                candidate.title = event.optString("title").ifBlank { candidate.title }
                candidate.platform = event.optString("platform").ifBlank { candidate.platform }
                candidate.thumbnail = event.optString("thumbnail").ifBlank { candidate.thumbnail }
                candidate.reason = when (type) {
                    "save" -> "You saved this video"
                    "watch_complete" -> "You watched this all the way through"
                    "replay" -> "You watched this more than once"
                    else -> "You spent time watching this"
                }
            }
        }

        val recentlyRecommended = runCatching {
            JSONArray(state.getString(KEY_RECENT_URLS, "[]")).let { array ->
                (0 until array.length()).mapNotNull { array.optString(it).takeIf(String::isNotBlank) }.toSet()
            }
        }.getOrDefault(emptySet())

        val activeOrCompletedUrls = runCatching {
            WorkManager.getInstance(applicationContext).getWorkInfosByTag(DownloadWorker.TAG).get()
                .filter { work ->
                    work.state == androidx.work.WorkInfo.State.RUNNING ||
                        work.state == androidx.work.WorkInfo.State.ENQUEUED ||
                        work.state == androidx.work.WorkInfo.State.BLOCKED ||
                        (work.state == androidx.work.WorkInfo.State.SUCCEEDED &&
                            work.outputData.getString("status") == "completed")
                }
                .mapNotNull { work ->
                    DownloadTaskManager.dataFor(work, applicationContext)
                        .getString(DownloadWorker.KEY_URL)?.takeIf(String::isNotBlank)
                }.toSet()
        }.getOrDefault(emptySet())

        val best = candidates.values
            .asSequence()
            .filter { it.score >= MIN_SCORE && it.url !in blockedAt }
            .filter { it.url !in recentlyRecommended && it.url !in activeOrCompletedUrls }
            .maxWithOrNull(compareBy<Candidate> { it.score }.thenBy { it.lastEngagedAt })
            ?: return Result.success()

        return try {
            val manager = applicationContext.getSystemService(NotificationManager::class.java)
            if (Build.VERSION.SDK_INT >= 26) {
                manager.createNotificationChannel(
                    NotificationChannel(CHANNEL_ID, "Smart download suggestions",
                        NotificationManager.IMPORTANCE_DEFAULT).apply {
                        description = "Occasional offline-download suggestions based on your on-device viewing activity."
                    }
                )
            }
            val openIntent = Intent(applicationContext, SearchActivity::class.java).apply {
                putExtra(EXTRA_ANALYZE_URL, best.url)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            }
            val pendingIntent = PendingIntent.getActivity(
                applicationContext, best.url.hashCode(), openIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or
                    (if (Build.VERSION.SDK_INT >= 23) PendingIntent.FLAG_IMMUTABLE else 0)
            )
            val detail = listOf(best.reason, best.platform.takeIf(String::isNotBlank))
                .filterNotNull().joinToString(" · ")
            val thumbnailBitmap = loadNotificationThumbnail(best.thumbnail, best.url)
            val notificationBuilder = NotificationCompat.Builder(applicationContext, CHANNEL_ID)
                .setSmallIcon(android.R.drawable.stat_sys_download_done)
                .setContentTitle(best.title)
                .setContentText("Recommended for offline viewing · ${best.platform}")
                .setContentIntent(pendingIntent)
                .addAction(android.R.drawable.stat_sys_download, "Download", pendingIntent)
                .setAutoCancel(true)
                .setOnlyAlertOnce(true)
                .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            if (thumbnailBitmap != null) {
                notificationBuilder.setLargeIcon(thumbnailBitmap)
                    .setStyle(NotificationCompat.BigPictureStyle()
                        .bigPicture(thumbnailBitmap)
                        .setSummaryText("$detail · Tap Download to choose quality."))
            } else {
                notificationBuilder.setStyle(
                    NotificationCompat.BigTextStyle().bigText("$detail. Tap Download to choose a quality.")
                )
            }
            val notification = notificationBuilder.build()
            NotificationManagerCompat.from(applicationContext).notify(NOTIFICATION_ID, notification)

            val history = JSONArray()
            (recentlyRecommended + best.url).toList().takeLast(30).forEach { history.put(it) }
            state.edit()
                .putLong(KEY_LAST_SENT_AT, now)
                .putString(KEY_RECENT_URLS, history.toString())
                .apply()
            Result.success()
        } catch (error: SecurityException) {
            android.util.Log.w("MobsterDownloadTips", "Notification permission is unavailable.", error)
            Result.success()
        } catch (error: Exception) {
            android.util.Log.e("MobsterDownloadTips", "Could not post download suggestion.", error)
            Result.retry()
        }
    }

    private fun loadNotificationThumbnail(candidateUrl: String, videoUrl: String): Bitmap? {
        val resolvedUrl = candidateUrl.takeIf { it.startsWith("https://") || it.startsWith("http://") }
            ?: run {
                val id = Regex("(?:/shorts/|/watch\\?(?:[^#]*&)?v=|youtu\\.be/)([A-Za-z0-9_-]{6,})")
                    .find(videoUrl)?.groupValues?.getOrNull(1)
                id?.let { "https://i.ytimg.com/vi/$it/hqdefault.jpg" }
            } ?: return null
        return runCatching {
            val connection = URL(resolvedUrl).openConnection().apply {
                connectTimeout = 2500
                readTimeout = 2500
                setRequestProperty("User-Agent", "Mobster/1.0")
            }
            connection.getInputStream().use { BitmapFactory.decodeStream(it) }
        }.getOrNull()
    }

    companion object {
        const val KEY_ENABLED = "download_recommendations_enabled"
        private const val PREFS = "mobster_download_recommendations"
        private const val KEY_LAST_SENT_AT = "last_sent_at"
        private const val KEY_RECENT_URLS = "recent_urls"
        private const val CHANNEL_ID = "mobster_download_suggestions"
        private const val NOTIFICATION_ID = 0x4D0B
        private const val MIN_SCORE = 4
        private const val COOLDOWN_MS = 24L * 60L * 60L * 1000L
        private const val MAX_EVENT_AGE_MS = 30L * 24L * 60L * 60L * 1000L
        const val UNIQUE_WORK_NAME = "mobster-smart-download-suggestions"

        private const val CHECK_WORK_NAME = "mobster-smart-download-suggestions-check"

        /** Debounced one-shot check after a meaningful local engagement event. */
        fun scheduleCheck(context: Context) {
            val enabled = context.getSharedPreferences("vidzap_settings", Context.MODE_PRIVATE)
                .getBoolean(KEY_ENABLED, true)
            if (!enabled) return
            val request = OneTimeWorkRequestBuilder<DownloadRecommendationWorker>().build()
            WorkManager.getInstance(context).enqueueUniqueWork(
                CHECK_WORK_NAME,
                ExistingWorkPolicy.KEEP,
                request
            )
        }
    }
}
