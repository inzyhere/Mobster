package com.inzyhere.universalvideoextractor

import android.content.Context
import android.os.Environment
import android.widget.Toast
import androidx.work.Data
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException
import java.net.URL
import java.security.MessageDigest
import javax.net.ssl.HttpsURLConnection

/** Native audio is transferred directly, never through the external extractor. */
internal object NativeMusicDownload {
    class Denied : IOException("Native music download unavailable")
    private const val MAX_BYTES = 5L * 1024 * 1024 * 1024
    private val enqueueLock = Mutex()
    private val extensions = mapOf("audio/mpeg" to "mp3", "audio/mp3" to "mp3",
        "audio/flac" to "flac", "audio/ogg" to "ogg", "application/ogg" to "ogg", "audio/mp4" to "m4a")

    fun taskTag(owner: String?, key: String?): String? {
        val id = key?.let(MobsterMusicFeedApi::contentId) ?: return null
        val account = runCatching { java.util.UUID.fromString(owner).toString() }.getOrNull() ?: return null
        return "native-audio:" + account + ":" + id
    }

    suspend fun enqueueWithFeedback(context: Context, track: PlayerQueueItem, owner: String) {
        try {
            val queued = withContext(Dispatchers.IO) {
                enqueueLock.withLock {
                    check(MobsterSession.accountId.value == owner)
                    // The feed hint may have become stale. Do not enqueue a denied track.
                    if (!MobsterMusicFeedApi.canDownload(track.url, owner)) throw Denied()
                    val id = MobsterMusicFeedApi.contentId(track.url) ?: error("Invalid track")
                    val account = java.util.UUID.fromString(owner).toString()
                    val root = context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: context.filesDir
                    val directory = File(root, "mobster_jobs/" + java.util.UUID.randomUUID())
                    val manager = WorkManager.getInstance(context)
                    val unique = DownloadWorker.uniqueName(directory.name)
                    val tag = taskTag(account, track.url) ?: error("Invalid track")
                    if (manager.getWorkInfosByTag(tag).get().any {
                            !it.state.isFinished || it.outputData.getString("status") == "paused"
                        }) {
                        false
                    } else {
                        check(directory.exists() || directory.mkdirs())
                        File(directory, "control").delete()
                        val data = Data.Builder()
                            .putString(DownloadWorker.KEY_URL, track.url)
                            .putString(DownloadWorker.KEY_FORMAT, DownloadWorker.NATIVE_AUDIO_FORMAT)
                            .putString(DownloadWorker.KEY_NATIVE_OWNER, account)
                            .putString(DownloadWorker.KEY_TITLE, track.title.take(300))
                            .putString(DownloadWorker.KEY_JOB_DIR, directory.absolutePath).build()
                        val request = OneTimeWorkRequestBuilder<DownloadWorker>()
                            .setConstraints(DownloadWorker.networkConstraints(context))
                            .setInputData(data).addTag(DownloadWorker.TAG).addTag(tag).build()
                        DownloadTaskManager.record(context, request.id, data)
                        check(MobsterSession.accountId.value == owner)
                        manager.enqueueUniqueWork(unique, ExistingWorkPolicy.KEEP, request).result.get()
                        true
                    }
                }
            }
            Toast.makeText(context, if (queued) "Download queued" else "Already queued", Toast.LENGTH_SHORT).show()
        } catch (e: CancellationException) { throw e }
        catch (_: Exception) { Toast.makeText(context, "Could not queue audio", Toast.LENGTH_SHORT).show() }
    }

    suspend fun transfer(key: String, owner: String, title: String, directory: File, control: File,
                         progress: suspend (Int) -> Unit): File {
        val id = MobsterMusicFeedApi.contentId(key) ?: throw Denied()
        fun checkOwner() {
            if (MobsterSession.accountId.value != owner) throw Denied()
            val command = runCatching { control.takeIf { it.exists() }?.readText()?.trim() }.getOrNull()
            if (command == "pause" || command == "cancel") throw Denied()
        }
        checkOwner()
        val grant = try { MobsterMusicFeedApi.downloadGrant(key, owner) }
        catch (e: CancellationException) { throw e }
        catch (e: AccountError) {
            if (e.status in setOf(400, 401, 403, 404)) throw Denied()
            throw IOException("Audio authorization temporarily unavailable")
        } catch (_: Exception) { throw IOException("Audio authorization unavailable") }
        val hash = grant.optString("sha256")
        val ext = extensions[grant.optString("mimeType")] ?: throw Denied()
        if (grant.optString("contentId") != id || !hash.matches(Regex("[0-9a-f]{64}")) ||
            grant.optInt("expiresInSeconds") !in 1..300) throw Denied()
        val url = try { URL(grant.getString("downloadUrl")) } catch (_: Exception) { throw Denied() }
        if (url.protocol != "https" || url.host.isBlank() || url.userInfo != null || url.ref != null) throw Denied()
        val safeTitle = title.map { if (it.isLetterOrDigit() || it in " -_") it else '_' }
            .joinToString("").trim().take(80).ifBlank { "Mobster audio" }
        val temporary = File(directory, "native-transfer.part")
        val output = File(directory, safeTitle + "-" + id.take(8) + "." + ext)
        var finished = false
        var http: HttpsURLConnection? = null
        try {
            checkOwner()
            val connection = (url.openConnection() as HttpsURLConnection).apply {
                instanceFollowRedirects = false
                connectTimeout = 15000
                readTimeout = 15000
                useCaches = false
                setRequestProperty("Accept-Encoding", "identity")
            }
            http = connection
            if (connection.responseCode != 200) throw IOException("Audio transfer unavailable")
            val total = connection.contentLengthLong
            if (total > MAX_BYTES || total == 0L) throw Denied()
            val digest = MessageDigest.getInstance("SHA-256")
            var copied = 0L
            var lastPercent = -1
            connection.inputStream.buffered().use { input ->
                temporary.outputStream().buffered().use { out ->
                    val buffer = ByteArray(256 * 1024)
                    while (true) {
                        currentCoroutineContext().ensureActive()
                        checkOwner()
                        val n = input.read(buffer)
                        if (n < 0) break
                        copied += n
                        if (copied > MAX_BYTES || (total > 0L && copied > total)) throw Denied()
                        digest.update(buffer, 0, n)
                        out.write(buffer, 0, n)
                        val percent = if (total > 0) (copied * 100 / total).toInt().coerceIn(0, 99) else 0
                        if (percent != lastPercent) { progress(percent); lastPercent = percent }
                    }
                }
            }
            checkOwner()
            val actual = digest.digest().joinToString("") { "%02x".format(it.toInt() and 255) }
            if (copied <= 0 || (total > 0 && copied != total) || actual != hash) throw Denied()
            if (output.exists() && !output.delete()) throw IOException("Could not replace temporary audio")
            if (!temporary.renameTo(output)) throw IOException("Could not finalize temporary audio")
            finished = true
            return output
        } catch (e: CancellationException) { throw e }
        catch (e: Denied) { throw e }
        catch (_: Exception) {
            // Never expose an exception containing a presigned URL in task history/logs.
            throw IOException("Audio transfer interrupted")
        } finally {
            http?.disconnect()
            temporary.delete()
            if (!finished) output.delete()
        }
    }
}
