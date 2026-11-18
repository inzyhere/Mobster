package com.inzyhere.universalvideoextractor

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ContentValues
import android.content.Context
import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMuxer
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import androidx.core.app.NotificationCompat
import androidx.work.CoroutineWorker
import androidx.work.ForegroundInfo
import androidx.work.WorkerParameters
import androidx.work.Data
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.async
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.nio.ByteBuffer
import java.util.UUID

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
        val progressFile = File(jobDir, "progress.json")
        val controlFile = File(jobDir, "control")
        controlFile.delete()

        createChannel()
        setForeground(foregroundInfo(title, 0, "Preparing download"))
        try {
            if (!Python.isStarted()) Python.start(AndroidPlatform(applicationContext))
            val downloader = kotlinx.coroutines.CoroutineScope(currentCoroutineContext()).async(Dispatchers.IO) {
                Python.getInstance().getModule("ytdlp_bridge")
                    .callAttr("download", url, format, jobDir.absolutePath,
                        progressFile.absolutePath, controlFile.absolutePath).toString()
            }
            while (!downloader.isCompleted) {
                val progress = readProgress(progressFile)
                val percent = progress.optInt("percent", 0).coerceIn(0, 100)
                val speed = progress.optString("speed", "")
                val line = if (speed.isNotBlank()) "$percent% · $speed" else "$percent% downloaded"
                setProgress(Data.Builder().putInt("percent", percent).putString("status", line).build())
                setForeground(foregroundInfo(title, percent, line))
                delay(800)
            }
            val json = JSONObject(downloader.await())
            if (json.optBoolean("paused", false)) {
                val savedPercent = readProgress(progressFile).optInt("percent", 0)
                setProgress(Data.Builder().putInt("percent", savedPercent).putString("status", "Paused").build())
                updateNotification(title, savedPercent, "Paused")
                return Result.success(Data.Builder().putString("status", "paused").putInt("percent", savedPercent).build())
            }
            if (!json.optBoolean("ok", true)) throw IllegalStateException(json.optString("error", "Download failed"))
            val source = if (json.optBoolean("needs_merge", false)) {
                val video = File(json.getString("video_path"))
                val audio = File(json.getString("audio_path"))
                val merged = withContext(Dispatchers.IO) { mergeStreams(video, audio) }
                video.delete(); audio.delete()
                merged
            } else File(json.getString("path"))
            val uri = withContext(Dispatchers.IO) { publish(source) }
            if (uri == null) throw IllegalStateException("Download completed but could not be saved to the selected folder.")
            setProgress(Data.Builder().putInt("percent", 100).putString("status", "Completed").build())
            updateNotification(title, 100, "Download complete")
            return Result.success(Data.Builder().putString("status", "completed").putString("uri", uri.toString()).build())
        } catch (e: Exception) {
            if (controlFile.exists() && controlFile.readText().trim() == "pause") {
                val savedPercent = readProgress(progressFile).optInt("percent", 0)
                updateNotification(title, savedPercent, "Paused")
                return Result.success(Data.Builder().putString("status", "paused").putInt("percent", savedPercent).build())
            }
            updateNotification(title, 0, "Download failed")
            return if (runAttemptCount < 3) Result.retry()
                else Result.failure(Data.Builder().putString("error", e.message ?: "Download failed").build())
        }
    }

    private fun readProgress(file: File): JSONObject = try {
        if (file.exists()) JSONObject(file.readText()) else JSONObject()
    } catch (_: Exception) { JSONObject() }

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            val manager = applicationContext.getSystemService(NotificationManager::class.java)
            manager.createNotificationChannel(NotificationChannel(channelId, "Vidzap downloads", NotificationManager.IMPORTANCE_LOW))
        }
    }

    private fun notification(title: String, percent: Int, message: String) =
        NotificationCompat.Builder(applicationContext, channelId)
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle(title)
            .setContentText(message)
            .setOnlyAlertOnce(true)
            .setOngoing(percent in 0..99 && message != "Paused")
            .setProgress(100, percent, percent == 0)
            .build()

    private fun foregroundInfo(title: String, percent: Int, message: String): ForegroundInfo {
        val n = notification(title, percent, message)
        return if (Build.VERSION.SDK_INT >= 29) ForegroundInfo(notificationId, n, android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
            else ForegroundInfo(notificationId, n)
    }

    private fun updateNotification(title: String, percent: Int, message: String) {
        applicationContext.getSystemService(NotificationManager::class.java)
            .notify(notificationId, notification(title, percent, message))
    }

    private fun publish(source: File): android.net.Uri? {
        if (Build.VERSION.SDK_INT < 29) return null
        val prefs = applicationContext.getSharedPreferences("vidzap_settings", 0)
        val movies = (prefs.getString("download_location", "Downloads/Vidzap") ?: "").startsWith("Movies/")
        val path = if (movies) Environment.DIRECTORY_MOVIES + "/Vidzap" else Environment.DIRECTORY_DOWNLOADS + "/Vidzap"
        val mime = when (source.extension.lowercase()) {
            "mp4", "m4v" -> "video/mp4"; "webm" -> "video/webm"; "mp3" -> "audio/mpeg"
            "m4a", "aac" -> "audio/mp4"; else -> "application/octet-stream"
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

    private fun mergeStreams(video: File, audio: File): File {
        val output = File(video.parentFile, video.nameWithoutExtension + "_Vidzap.mp4")
        val ve = MediaExtractor(); val ae = MediaExtractor()
        var muxer: MediaMuxer? = null; var started = false
        try {
            ve.setDataSource(video.absolutePath); ae.setDataSource(audio.absolutePath)
            var vt = -1; var at = -1; var vf: MediaFormat? = null; var af: MediaFormat? = null
            for (i in 0 until ve.trackCount) { val f=ve.getTrackFormat(i); if (f.getString(MediaFormat.KEY_MIME)?.startsWith("video/")==true) { vt=i; vf=f; break } }
            for (i in 0 until ae.trackCount) { val f=ae.getTrackFormat(i); if (f.getString(MediaFormat.KEY_MIME)?.startsWith("audio/")==true) { at=i; af=f; break } }
            if (vt<0 || at<0 || vf==null || af==null) error("Downloaded streams are not compatible with MP4 merging.")
            ve.selectTrack(vt); ae.selectTrack(at)
            muxer=MediaMuxer(output.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
            val ov=muxer.addTrack(vf); val oa=muxer.addTrack(af); muxer.start(); started=true
            fun copy(ex: MediaExtractor, track: Int, f: MediaFormat) {
                val max=if(f.containsKey(MediaFormat.KEY_MAX_INPUT_SIZE)) f.getInteger(MediaFormat.KEY_MAX_INPUT_SIZE) else 1024*1024
                val buffer=ByteBuffer.allocateDirect(maxOf(max, 1024*1024)); val info=MediaCodec.BufferInfo()
                while(true) { buffer.clear(); val size=ex.readSampleData(buffer,0); if(size<0) break
                    info.set(0,size,ex.sampleTime,ex.sampleFlags); muxer!!.writeSampleData(track,buffer,info); if(!ex.advance()) break }
            }
            copy(ve,ov,vf); copy(ae,oa,af)
            return output
        } catch(e: Exception) { output.delete(); throw e }
        finally { if(started) try { muxer?.stop() } catch(_:Exception){}; try{muxer?.release()}catch(_:Exception){}; ve.release(); ae.release() }
    }

    companion object {
        const val KEY_URL = "url"; const val KEY_FORMAT = "format"; const val KEY_TITLE = "title"; const val KEY_JOB_DIR = "job_dir"
        const val TAG = "vidzap-download"
        fun uniqueName(id: UUID) = "vidzap-download-$id"
    }
}
