package com.inzyhere.universalvideoextractor

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ContentValues
import android.content.Context
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.content.Intent
import android.os.Build
import android.app.ActivityManager
import android.os.Environment
import android.provider.MediaStore
import androidx.core.app.NotificationCompat
import androidx.documentfile.provider.DocumentFile
import androidx.work.CoroutineWorker
import androidx.work.ForegroundInfo
import androidx.work.WorkerParameters
import androidx.work.WorkManager
import androidx.work.Data
import com.arthenica.ffmpegkit.FFmpegKit
import com.arthenica.ffmpegkit.ReturnCode
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.async
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.util.UUID
import java.util.concurrent.atomic.AtomicReference

class DownloadWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    private val notificationId = id.hashCode()
    private val channelId = "vidzap_downloads"

    override suspend fun doWork(): Result {
        val url = inputData.getString(KEY_URL) ?: return Result.failure()
        val format = inputData.getString(KEY_FORMAT) ?: return Result.failure()
        val title = inputData.getString(KEY_TITLE) ?: "Vidzap download"
        val root = File(applicationContext.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS), "vidzap_jobs")
        if (!root.exists()) root.mkdirs()
        val jobDir = File(inputData.getString(KEY_JOB_DIR) ?: File(root, id.toString()).absolutePath).apply { mkdirs() }
        val headersFile = inputData.getString(KEY_HEADERS_FILE)?.let(::File)
        val headersJson = runCatching { MediaRequestHeaders.readPersisted(headersFile) }.getOrDefault("{}")
        val downloadPreferences = applicationContext.getSharedPreferences("vidzap_settings", Context.MODE_PRIVATE)
        val wifiOnlyNow = downloadPreferences.getBoolean("downloads_wifi_only", false)
        val isWifiNow = MobsterNetworkPolicy.hasValidatedWifi(applicationContext)
        if (wifiOnlyNow && !isWifiNow) {
            setProgress(jobProgress(0, "Waiting for Wi-Fi"))
            return Result.retry()
        }
        var removeHeadersAfterFinish = false
        val progressFile = File(jobDir, "progress.json")
        val controlFile = File(jobDir, "control")
        // Preserve commands written while this work item is waiting in WorkManager's queue.

        createChannel()
        try {
            var foregroundStartBlocked = false
            var foregroundPublished = false
            suspend fun publishDownloadStatus(percent: Int, message: String) {
                // Android 12+ may reject starting WorkManager's foreground service
                // after the user has left the app. Promote only while Mobster is
                // visibly in use; otherwise keep the durable WorkManager task and
                // publish an ordinary progress notification.
                if (!foregroundStartBlocked && !foregroundPublished && !isAppVisible()) {
                    foregroundStartBlocked = true
                    android.util.Log.i("MobsterDownload", "App is backgrounded; skipping foreground-service promotion.")
                }
                if (!foregroundStartBlocked && !foregroundPublished) {
                    try {
                        setForeground(foregroundInfo(title, percent, message))
                        foregroundPublished = true
                    } catch (error: Exception) {
                        val isBackgroundStartDenied = generateSequence<Throwable>(error) { it.cause }
                            .any { cause ->
                                cause.javaClass.name == "android.app.ForegroundServiceStartNotAllowedException" ||
                                    cause.message.orEmpty().contains("mAllowStartForeground false", ignoreCase = true) ||
                                    cause.message.orEmpty().contains("startForegroundService() not allowed", ignoreCase = true)
                            }
                        if (!isBackgroundStartDenied) throw error
                        foregroundStartBlocked = true
                        android.util.Log.w(
                            "MobsterDownload",
                            "Android denied foreground-service promotion; continuing as a regular WorkManager job.",
                            error
                        )
                    }
                }
                if (foregroundStartBlocked || foregroundPublished) updateNotification(title, percent, message)
            }
            publishDownloadStatus(0, "Preparing download")
            setProgress(jobProgress(0, "Preparing download"))
            // Honour a command sent while this job was waiting for a free slot.
            val queuedCommand = runCatching { controlFile.takeIf { it.exists() }?.readText()?.trim()?.lowercase() }.getOrNull()
            if (queuedCommand == "cancel") {
                removeHeadersAfterFinish = true
                return Result.success(jobResult("cancelled", 0).build())
            }
            if (queuedCommand == "pause") {
                postPausedNotification(title, 0)
                return Result.success(jobResult("paused", 0).build())
            }
            if (!Python.isStarted()) Python.start(AndroidPlatform(applicationContext))
            val playlistMode = inputData.getBoolean(KEY_PLAYLIST_MODE, false)
            val downloader = kotlinx.coroutines.CoroutineScope(currentCoroutineContext()).async(Dispatchers.IO) {
                val module = Python.getInstance().getModule("ytdlp_bridge")
                if (playlistMode) {
                    module.callAttr("download_playlist", url, format, jobDir.absolutePath,
                        progressFile.absolutePath, controlFile.absolutePath,
                        applicationContext.applicationInfo.nativeLibraryDir + "/libqjs.so", headersJson).toString()
                } else {
                    module.callAttr("download", url, format, jobDir.absolutePath,
                        progressFile.absolutePath, controlFile.absolutePath,
                        applicationContext.applicationInfo.nativeLibraryDir + "/libqjs.so", headersJson).toString()
                }
            }
            while (!downloader.isCompleted) {
                val progress = readProgress(progressFile)
                val percent = progress.optInt("percent", 0).coerceIn(0, 100)
                val speed = progress.optString("speed", "")
                val status = progress.optString("status", "")
                val downloadedBytes = progress.optLong("downloaded_bytes", 0L)
                val totalBytes = progress.optLong("total_bytes", 0L)
                val byteSummary = if (totalBytes > 0L) {
                    "${android.text.format.Formatter.formatShortFileSize(applicationContext, downloadedBytes)} / " +
                        android.text.format.Formatter.formatShortFileSize(applicationContext, totalBytes)
                } else ""
                val line = listOf("$percent%", byteSummary, speed).filter { it.isNotBlank() }.joinToString(" · ")
                    .ifBlank { status.ifBlank { "$percent% downloaded" } }
                setProgress(jobProgress(percent, line))
                publishDownloadStatus(percent, line)
                delay(800)
            }
            val json = JSONObject(downloader.await())
            if (json.optBoolean("paused", false)) {
                val savedPercent = readProgress(progressFile).optInt("percent", 0)
                setProgress(jobProgress(savedPercent, "Paused"))
                postPausedNotification(title, savedPercent)
                return Result.success(jobResult("paused", savedPercent).build())
            }
            if (json.optBoolean("cancelled", false)) {
                removeHeadersAfterFinish = true
                return Result.success(jobResult("cancelled", readProgress(progressFile).optInt("percent", 0)).build())
            }
            if (!json.optBoolean("ok", true)) throw IllegalStateException(json.optString("error", "Download failed"))
            var source = if (playlistMode) {
                val items = json.optJSONArray("items")
                    ?: throw IllegalStateException("The playlist downloader returned no video list.")
                if (items.length() == 0) throw IllegalStateException("No playlist videos were downloaded.")
                val partsDir = File(jobDir, "playlist_parts").apply { mkdirs() }
                val normalizedParts = ArrayList<File>(items.length())
                for (index in 0 until items.length()) {
                    val item = items.getJSONObject(index)
                    val itemNumber = item.optInt("index", index + 1)
                    val statusText = "Preparing video $itemNumber of \${items.length()} for the final file"
                    setProgress(jobProgress((index * 100 / items.length()).coerceIn(0, 99), statusText))
                    publishDownloadStatus((index * 100 / items.length()).coerceIn(0, 99), statusText)
                    val clip = if (item.optBoolean("needs_merge", false)) {
                        val video = File(item.getString("video_path"))
                        val audio = File(item.getString("audio_path"))
                        val merged = withContext(Dispatchers.IO) {
                            mergeWithFfmpeg(video, audio, item.optString("output_ext", "mp4"), controlFile)
                        }
                        video.delete()
                        audio.delete()
                        merged
                    } else File(item.getString("path"))
                    val normalized = File(partsDir, "part_%05d.mp4".format(itemNumber))
                    withContext(Dispatchers.IO) { normalizePlaylistPart(clip, normalized, controlFile) }
                    if (clip != normalized) clip.delete()
                    normalizedParts.add(normalized)
                }
                val concatList = File(partsDir, "concat.txt")
                concatList.writeText(normalizedParts.joinToString("\n") { "file '\${it.name}'" } + "\n")
                val combined = File(jobDir, "Complete_Course.mp4")
                setProgress(jobProgress(99, "Combining \${items.length()} videos into one MP4"))
                publishDownloadStatus(99, "Combining \${items.length()} videos into one MP4")
                withContext(Dispatchers.IO) { concatenatePlaylistParts(concatList, combined, controlFile) }
                combined
            } else if (json.optBoolean("needs_merge", false)) {
                val video = File(json.getString("video_path"))
                val audio = File(json.getString("audio_path"))
                setProgress(jobProgress(99, "Merging audio and video with FFmpeg"))
                publishDownloadStatus(99, "Merging audio and video")
                val outputExt = json.optString("output_ext", "mp4")
                val merged = withContext(Dispatchers.IO) { mergeWithFfmpeg(video, audio, outputExt, controlFile) }
                video.delete(); audio.delete()
                merged
            } else File(json.getString("path"))
            val audioConversion = inputData.getString(KEY_AUDIO_CONVERSION).orEmpty().lowercase()
            if (audioConversion in setOf("mp3", "m4a", "flac", "wav", "ogg") &&
                !source.extension.equals(audioConversion, true)
            ) {
                val conversionLabel = "Converting audio to ${audioConversion.uppercase()}"
                setProgress(jobProgress(98, conversionLabel))
                publishDownloadStatus(98, conversionLabel)
                source = withContext(Dispatchers.IO) {
                    convertAudioToFormat(source, audioConversion, controlFile)
                }
            }
            // Subtitle sidecars are optional: a source may expose none, or its
            // subtitle endpoint may reject a second metadata request. Never fail
            // an otherwise successful media download because captions are absent.
            val subtitleUris = if (playlistMode) emptyList() else withContext(Dispatchers.IO) {
                runCatching {
                    val subtitleDir = File(jobDir, "subtitles").apply { mkdirs() }
                    val subtitleJson = Python.getInstance().getModule("ytdlp_bridge")
                        .callAttr("download_subtitles", url, subtitleDir.absolutePath,
                            applicationContext.applicationInfo.nativeLibraryDir + "/libqjs.so",
                            headersJson).toString()
                    val paths = JSONObject(subtitleJson).optJSONArray("paths")
                    buildList {
                        if (paths != null) for (index in 0 until paths.length()) {
                            val file = File(paths.optString(index))
                            if (file.isFile && file.length() > 0L) {
                                publish(file)?.let { add(it.toString()) }
                            }
                        }
                    }
                }.getOrDefault(emptyList())
            }
            val uri = withContext(Dispatchers.IO) { publish(source) }
            if (uri == null) throw IllegalStateException("Download completed but could not be saved to the selected folder.")
            setProgress(jobProgress(100, "Completed"))
            postCompletionNotification(title)
            removeHeadersAfterFinish = true
            val result = jobResult("completed", 100).putString("uri", uri.toString())
            if (subtitleUris.isNotEmpty()) result.putString("subtitle_uris", subtitleUris.joinToString("\n"))
            if (playlistMode) {
                runCatching {
                    File(jobDir, "playlist_parts").deleteRecursively()
                    jobDir.listFiles()?.filter { it.isDirectory && it.name.startsWith("item_") }?.forEach { it.deleteRecursively() }
                }
            }
            return Result.success(result.build())
        } catch (e: kotlinx.coroutines.CancellationException) {
            // Keep request headers and partial transfer files so an interrupted
            // task can be resumed from its persisted metadata.
            throw e
        } catch (e: Exception) {
            val controlCommand = runCatching { controlFile.takeIf { it.exists() }?.readText()?.trim() }.getOrNull()
            if (controlCommand == "cancel") {
                removeHeadersAfterFinish = true
                return Result.success(jobResult("cancelled", readProgress(progressFile).optInt("percent", 0)).build())
            }
            if (controlCommand == "pause") {
                val savedPercent = readProgress(progressFile).optInt("percent", 0)
                postPausedNotification(title, savedPercent)
                return Result.success(jobResult("paused", savedPercent).build())
            }
            val reason = (e.message ?: e.javaClass.simpleName.ifBlank { "Unknown download error" })
                .replace("\n", " ").replace("\r", " ").take(700)
            runCatching { File(jobDir, "last_error.txt").writeText(reason) }
            val nonRetryableAccessFailure = listOf(
                "anti-bot verification", "proof-of-origin token",
                "requires an account", "requires subscription",
                "drm-protected", "unavailable for this request",
                "rate-limiting requests", "denied this request"
            ).any { marker -> reason.contains(marker, ignoreCase = true) }
            if (runAttemptCount < 3 && !nonRetryableAccessFailure) {
                updateNotification(title, 0, "Retrying · $reason")
                return Result.retry()
            }
            // WorkManager removes its foreground notification when a worker
            // returns failure. Post a separate terminal notification so users
            // can see the actual reason instead of a disappearing download.
            val lastPercent = readProgress(progressFile).optInt("percent", 0).coerceIn(0, 99)
            postFailureNotification(title, reason)
            // Retryable attempts retain encrypted browser cookies; only the
            // terminal failure path removes the credentials for this task.
            removeHeadersAfterFinish = true
            return Result.failure(jobResult("failed", lastPercent).putString("error", reason).build())
        } finally {
            if (removeHeadersAfterFinish) MediaRequestHeaders.deletePersisted(headersFile)
        }
    }

    private fun isAppVisible(): Boolean {
        val process = ActivityManager.RunningAppProcessInfo()
        ActivityManager.getMyMemoryState(process)
        return process.importance == ActivityManager.RunningAppProcessInfo.IMPORTANCE_FOREGROUND ||
            process.importance == ActivityManager.RunningAppProcessInfo.IMPORTANCE_VISIBLE
    }

    private fun jobProgress(percent: Int, status: String): Data = Data.Builder()
        .putInt("percent", percent).putString("status", status)
        .putString(KEY_URL, inputData.getString(KEY_URL))
        .putString(KEY_FORMAT, inputData.getString(KEY_FORMAT))
        .putString(KEY_TITLE, inputData.getString(KEY_TITLE))
        .putString(KEY_JOB_DIR, inputData.getString(KEY_JOB_DIR))
        .putString(KEY_HEADERS_FILE, inputData.getString(KEY_HEADERS_FILE))
        .putString(KEY_AUDIO_CONVERSION, inputData.getString(KEY_AUDIO_CONVERSION))
        .putString(KEY_THUMBNAIL, inputData.getString(KEY_THUMBNAIL))
        .putBoolean(KEY_PLAYLIST_MODE, inputData.getBoolean(KEY_PLAYLIST_MODE, false))
        .putLong(KEY_SCHEDULED_AT, inputData.getLong(KEY_SCHEDULED_AT, 0L))
        .build()

    private fun jobResult(status: String, percent: Int): Data.Builder = Data.Builder()
        .putString("status", status).putInt("percent", percent)
        .putString(KEY_URL, inputData.getString(KEY_URL))
        .putString(KEY_FORMAT, inputData.getString(KEY_FORMAT))
        .putString(KEY_TITLE, inputData.getString(KEY_TITLE))
        .putString(KEY_JOB_DIR, inputData.getString(KEY_JOB_DIR))
        .putString(KEY_HEADERS_FILE, inputData.getString(KEY_HEADERS_FILE))
        .putString(KEY_AUDIO_CONVERSION, inputData.getString(KEY_AUDIO_CONVERSION))
        .putString(KEY_THUMBNAIL, inputData.getString(KEY_THUMBNAIL))
        .putBoolean(KEY_PLAYLIST_MODE, inputData.getBoolean(KEY_PLAYLIST_MODE, false))
        .putLong(KEY_SCHEDULED_AT, inputData.getLong(KEY_SCHEDULED_AT, 0L))

    private fun readProgress(file: File): JSONObject = try {
        if (file.exists()) JSONObject(file.readText()) else JSONObject()
    } catch (_: Exception) { JSONObject() }

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            val manager = applicationContext.getSystemService(NotificationManager::class.java)
            manager.createNotificationChannel(NotificationChannel(channelId, "Mobster downloads", NotificationManager.IMPORTANCE_LOW))
            manager.createNotificationChannel(
                NotificationChannel(completedChannelId, "Mobster download complete", NotificationManager.IMPORTANCE_DEFAULT)
            )
            manager.createNotificationChannel(
                NotificationChannel(failedChannelId, "Mobster download errors", NotificationManager.IMPORTANCE_DEFAULT)
            )
        }
    }

    private fun postCompletionNotification(title: String) {
        // Never reuse the foreground notification ID: WorkManager removes its
        // foreground notification when this worker returns Result.success().
        val completedId = notificationId xor Int.MIN_VALUE
        val completed = NotificationCompat.Builder(applicationContext, completedChannelId)
            .setSmallIcon(android.R.drawable.stat_sys_download_done)
            .setContentTitle(title)
            .setContentText("Download completed and saved")
            .setStyle(NotificationCompat.BigTextStyle().bigText("Your download is ready in the Mobster download folder."))
            .setAutoCancel(true)
            .setOngoing(false)
            .setOnlyAlertOnce(false)
            .setProgress(0, 0, false)
            .build()
        applicationContext.getSystemService(NotificationManager::class.java)
            .notify(completedId, completed)
    }

    private fun postFailureNotification(title: String, reason: String) {
        // Keep terminal failures separate from WorkManager's foreground ID.
        val failedId = notificationId xor 0x40000000
        val failed = NotificationCompat.Builder(applicationContext, failedChannelId)
            .setSmallIcon(android.R.drawable.stat_notify_error)
            .setContentTitle("$title · Download failed")
            .setContentText(reason)
            .setStyle(NotificationCompat.BigTextStyle().bigText(reason))
            .setOnlyAlertOnce(false)
            .setAutoCancel(true)
            .setOngoing(false)
            .setProgress(0, 0, false)
            .build()
        applicationContext.getSystemService(NotificationManager::class.java)
            .notify(failedId, failed)
    }

    private fun notification(title: String, percent: Int, message: String) =
        NotificationCompat.Builder(applicationContext, channelId)
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle(title)
            .setContentText(message)
            .setOnlyAlertOnce(true)
            .setOngoing(percent in 0..99 && message != "Paused")
            .setProgress(100, percent, percent == 0)
            .addAction(
                android.R.drawable.ic_media_pause,
                "Pause",
                actionPendingIntent(DownloadActionReceiver.ACTION_PAUSE)
            )
            .addAction(
                android.R.drawable.ic_menu_close_clear_cancel,
                "Cancel",
                actionPendingIntent(DownloadActionReceiver.ACTION_CANCEL)
            )
            .build()

    private fun foregroundInfo(title: String, percent: Int, message: String): ForegroundInfo {
        val n = notification(title, percent, message)
        return if (Build.VERSION.SDK_INT >= 29) ForegroundInfo(notificationId, n, android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
            else ForegroundInfo(notificationId, n)
    }

    private fun actionPendingIntent(action: String): PendingIntent {
        val intent = Intent(applicationContext, DownloadActionReceiver::class.java).apply {
            this.action = action
            putExtra(KEY_URL, inputData.getString(KEY_URL))
            putExtra(KEY_FORMAT, inputData.getString(KEY_FORMAT))
            putExtra(KEY_TITLE, inputData.getString(KEY_TITLE))
            putExtra(KEY_JOB_DIR, inputData.getString(KEY_JOB_DIR)
                ?: File(applicationContext.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS),
                    "vidzap_jobs/$id").absolutePath)
            putExtra(KEY_HEADERS_FILE, inputData.getString(KEY_HEADERS_FILE))
            putExtra(KEY_AUDIO_CONVERSION, inputData.getString(KEY_AUDIO_CONVERSION))
            putExtra(KEY_SCHEDULED_AT, inputData.getLong(KEY_SCHEDULED_AT, 0L))
        }
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or
            (if (Build.VERSION.SDK_INT >= 23) PendingIntent.FLAG_IMMUTABLE else 0)
        return PendingIntent.getBroadcast(applicationContext, notificationId, intent, flags)
    }

    private fun postPausedNotification(title: String, percent: Int) {
        val pausedId = DownloadActionReceiver.pausedNotificationId(
            inputData.getString(KEY_JOB_DIR) ?: id.toString()
        )
        val notification = NotificationCompat.Builder(applicationContext, channelId)
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle(title)
            .setContentText("Paused · $percent% downloaded")
            .setOnlyAlertOnce(true)
            .setOngoing(false)
            .setProgress(100, percent, false)
            .addAction(android.R.drawable.ic_media_play, "Resume",
                actionPendingIntent(DownloadActionReceiver.ACTION_RESUME))
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Cancel",
                actionPendingIntent(DownloadActionReceiver.ACTION_CANCEL))
            .build()
        applicationContext.getSystemService(NotificationManager::class.java).notify(pausedId, notification)
    }

    private fun updateNotification(title: String, percent: Int, message: String) {
        applicationContext.getSystemService(NotificationManager::class.java)
            .notify(notificationId, notification(title, percent, message))
    }

    private fun publish(source: File): android.net.Uri? {
        if (Build.VERSION.SDK_INT < 29) return null
        val prefs = applicationContext.getSharedPreferences("vidzap_settings", 0)
        val customTree = prefs.getString("download_tree_uri", null)
        val movies = (prefs.getString("download_location", "Downloads/Vidzap") ?: "").startsWith("Movies/")
        val path = if (movies) Environment.DIRECTORY_MOVIES + "/Vidzap" else Environment.DIRECTORY_DOWNLOADS + "/Vidzap"
        val mime = when (source.extension.lowercase()) {
            "mp4", "m4v" -> "video/mp4"; "webm" -> "video/webm"; "mp3" -> "audio/mpeg"
            "m4a", "aac" -> "audio/mp4"; "mkv" -> "application/x-matroska"
            "vtt" -> "text/vtt"; "srt" -> "application/x-subrip"
            "ass", "ssa" -> "text/x-ssa"; "ttml" -> "application/ttml+xml"
            else -> "application/octet-stream"
        }
        if (!customTree.isNullOrBlank()) {
            val tree = DocumentFile.fromTreeUri(applicationContext, android.net.Uri.parse(customTree))
                ?: throw IllegalStateException("The selected download folder is no longer available.")
            if (!tree.canWrite()) throw IllegalStateException("Vidzap cannot write to the selected folder. Choose it again in Settings.")
            val target = tree.createFile(mime, source.name)
                ?: throw IllegalStateException("Could not create the download file in the selected folder.")
            try {
                applicationContext.contentResolver.openOutputStream(target.uri)?.use { out ->
                    source.inputStream().use { it.copyTo(out) }
                } ?: throw IllegalStateException("Could not open the selected folder for writing.")
                source.delete()
                return target.uri
            } catch (e: Exception) {
                target.delete()
                throw e
            }
        }
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, source.name)
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
            put(MediaStore.MediaColumns.RELATIVE_PATH, path)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val collection = if (movies) MediaStore.Files.getContentUri("external") else MediaStore.Downloads.EXTERNAL_CONTENT_URI
        val uri = applicationContext.contentResolver.insert(collection, values) ?: return null
        try {
            applicationContext.contentResolver.openOutputStream(uri)?.use { out -> source.inputStream().use { it.copyTo(out) } }
            val done = ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }
            applicationContext.contentResolver.update(uri, done, null, null)
            source.delete()
            return uri
        } catch (e: Exception) {
            applicationContext.contentResolver.delete(uri, null, null)
            throw e
        }
    }

    private suspend fun normalizePlaylistPart(source: File, output: File, controlFile: File) {
        output.delete()
        val command = "-y -i '\${source.absolutePath}' -map 0:v:0 -map 0:a:0? " +
            "-c:v libx264 -preset ultrafast -crf 23 -pix_fmt yuv420p " +
            "-c:a aac -b:a 128k -movflags +faststart '\${output.absolutePath}'"
        val completed = AtomicReference<com.arthenica.ffmpegkit.FFmpegSession?>(null)
        val session = FFmpegKit.executeAsync(command, { finished -> completed.set(finished) }, null, null)
        while (completed.get() == null) {
            val control = runCatching { controlFile.takeIf { it.exists() }?.readText()?.trim()?.lowercase() }.getOrNull()
            if (control == "pause" || control == "cancel") {
                FFmpegKit.cancel(session.sessionId)
                while (completed.get() == null) kotlinx.coroutines.delay(100)
                output.delete()
                throw IllegalStateException(if (control == "pause") "VIDZAP_PAUSE_REQUESTED" else "VIDZAP_CANCEL_REQUESTED")
            }
            kotlinx.coroutines.delay(250)
        }
        val finished = completed.get() ?: session
        if (!ReturnCode.isSuccess(finished.returnCode) || !output.exists() || output.length() == 0L) {
            output.delete()
            throw IllegalStateException("Could not normalize a playlist video for concatenation: " +
                (finished.failStackTrace ?: finished.returnCode))
        }
    }

    private suspend fun concatenatePlaylistParts(listFile: File, output: File, controlFile: File) {
        output.delete()
        val command = "-y -f concat -safe 0 -i '\${listFile.absolutePath}' -c copy " +
            "-movflags +faststart '\${output.absolutePath}'"
        val completed = AtomicReference<com.arthenica.ffmpegkit.FFmpegSession?>(null)
        val session = FFmpegKit.executeAsync(command, { finished -> completed.set(finished) }, null, null)
        while (completed.get() == null) {
            val control = runCatching { controlFile.takeIf { it.exists() }?.readText()?.trim()?.lowercase() }.getOrNull()
            if (control == "pause" || control == "cancel") {
                FFmpegKit.cancel(session.sessionId)
                while (completed.get() == null) kotlinx.coroutines.delay(100)
                output.delete()
                throw IllegalStateException(if (control == "pause") "VIDZAP_PAUSE_REQUESTED" else "VIDZAP_CANCEL_REQUESTED")
            }
            kotlinx.coroutines.delay(250)
        }
        val finished = completed.get() ?: session
        if (!ReturnCode.isSuccess(finished.returnCode) || !output.exists() || output.length() == 0L) {
            output.delete()
            throw IllegalStateException("Could not combine the playlist videos: " +
                (finished.failStackTrace ?: finished.returnCode))
        }
    }

    private suspend fun convertAudioToFormat(source: File, targetFormat: String, controlFile: File): File {
        val format = targetFormat.lowercase()
        val output = File(source.parentFile, source.nameWithoutExtension + "." + format)
        val encoder = when (format) {
            "mp3" -> "-c:a libmp3lame -q:a 2"
            "m4a" -> "-c:a aac -b:a 192k -f ipod"
            "flac" -> "-c:a flac -compression_level 5"
            "wav" -> "-c:a pcm_s16le -f wav"
            "ogg" -> "-c:a libvorbis -q:a 5"
            else -> throw IllegalArgumentException("Unsupported audio output format: $format")
        }
        output.delete()
        val command = "-y -i '${source.absolutePath}' -map 0:a:0 -map_metadata 0 -vn $encoder '${output.absolutePath}'"
        val completed = AtomicReference<com.arthenica.ffmpegkit.FFmpegSession?>(null)
        val session = FFmpegKit.executeAsync(command, { finished -> completed.set(finished) }, null, null)
        while (completed.get() == null) {
            val control = runCatching { controlFile.takeIf { it.exists() }?.readText()?.trim()?.lowercase() }.getOrNull()
            if (control == "pause" || control == "cancel") {
                FFmpegKit.cancel(session.sessionId)
                while (completed.get() == null) kotlinx.coroutines.delay(100)
                output.delete()
                throw IllegalStateException(if (control == "pause") "VIDZAP_PAUSE_REQUESTED" else "VIDZAP_CANCEL_REQUESTED")
            }
            kotlinx.coroutines.delay(250)
        }
        val finished = completed.get() ?: session
        if (!ReturnCode.isSuccess(finished.returnCode) || !output.exists() || output.length() == 0L) {
            output.delete()
            throw IllegalStateException(
                "Audio conversion to ${format.uppercase()} failed: " +
                    (finished.failStackTrace ?: finished.returnCode)
            )
        }
        source.delete()
        return output
    }

    private suspend fun mergeWithFfmpeg(video: File, audio: File, requestedExtension: String, controlFile: File): File {
        val extension = requestedExtension.lowercase().takeIf { it in setOf("mp4", "webm", "mkv") } ?: "mkv"
        val output = File(video.parentFile, video.nameWithoutExtension + "_Vidzap." + extension)
        output.delete()
        // Stream-copy only: no re-encoding and no +faststart second pass.
        val command = "-y -i '${video.absolutePath}' -i '${audio.absolutePath}' " +
            "-map 0:v:0 -map 1:a:0 -c copy '${output.absolutePath}'"
        val completed = AtomicReference<com.arthenica.ffmpegkit.FFmpegSession?>(null)
        val session = FFmpegKit.executeAsync(command, { finished -> completed.set(finished) }, null, null)
        while (completed.get() == null) {
            val control = runCatching { controlFile.takeIf { it.exists() }?.readText()?.trim()?.lowercase() }.getOrNull()
            if (control == "pause" || control == "cancel") {
                FFmpegKit.cancel(session.sessionId)
                while (completed.get() == null) kotlinx.coroutines.delay(100)
                output.delete()
                throw IllegalStateException(if (control == "pause") "VIDZAP_PAUSE_REQUESTED" else "VIDZAP_CANCEL_REQUESTED")
            }
            kotlinx.coroutines.delay(250)
        }
        val finished = completed.get() ?: session
        if (!ReturnCode.isSuccess(finished.returnCode)) {
            output.delete()
            val details = finished.failStackTrace ?: "FFmpeg exit code: ${finished.returnCode}"
            throw IllegalStateException("FFmpeg could not merge the selected streams into ${extension.uppercase()}: $details")
        }
        if (!output.exists() || output.length() == 0L) {
            output.delete()
            throw IllegalStateException("FFmpeg reported success but produced an empty merged file.")
        }
        return output
    }

    companion object {
        const val KEY_URL = "url"; const val KEY_FORMAT = "format"; const val KEY_TITLE = "title"; const val KEY_JOB_DIR = "job_dir"; const val KEY_HEADERS_FILE = "headers_file"; const val KEY_AUDIO_CONVERSION = "audio_conversion"; const val KEY_THUMBNAIL = "thumbnail"; const val KEY_PLAYLIST_MODE = "playlist_mode"; const val KEY_SCHEDULED_AT = "scheduled_at"
        const val TAG = "vidzap-download"
        private const val completedChannelId = "mobster_downloads_completed"
        private const val failedChannelId = "mobster_downloads_failed"
        fun networkConstraints(context: Context): androidx.work.Constraints {
            val wifiOnly = context.getSharedPreferences("vidzap_settings", Context.MODE_PRIVATE)
                .getBoolean("downloads_wifi_only", false)
            val builder = androidx.work.Constraints.Builder()
            if (wifiOnly) {
                // Require the Wi-Fi transport itself. UNMETERED is not equivalent:
                // some Wi-Fi networks are metered and some cellular plans are not.
                val wifiRequest = NetworkRequest.Builder()
                    .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
                    .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                    .build()
                builder.setRequiredNetworkRequest(wifiRequest, androidx.work.NetworkType.CONNECTED)
            } else {
                builder.setRequiredNetworkType(androidx.work.NetworkType.CONNECTED)
            }
            return builder.build()
        }
        fun uniqueName(jobDirectoryName: String) = "mobster-download-$jobDirectoryName"
    }
}
