package com.inzyhere.universalvideoextractor

import android.content.Context
import android.util.AtomicFile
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
    class Interrupted : IOException("Audio transfer paused")
    class Temporary : IOException("Audio transfer temporarily unavailable")
    private const val MAX_BYTES = 5L * 1024 * 1024 * 1024
    private val enqueueLock = Mutex()
    private val extensions = mapOf("audio/mpeg" to "mp3", "audio/mp3" to "mp3",
        "audio/flac" to "flac", "audio/ogg" to "ogg", "application/ogg" to "ogg", "audio/mp4" to "m4a")

    private val assetExtensions = extensions + mapOf("video/mp4" to "mp4", "video/webm" to "webm",
        "image/jpeg" to "jpg", "image/png" to "png", "image/gif" to "gif", "image/webp" to "webp",
        "image/bmp" to "bmp")
    private fun assetId(key: String): String? = key.takeIf(MobsterCommunityMedia::isReference)
        ?.substringAfterLast('/')
    private suspend fun ownerGrant(key: String, owner: String): org.json.JSONObject {
        val id = assetId(key) ?: throw Denied()
        val query = if ("/community/assets/" in key) "?published=1" else "?published=1&post=1"
        return MobsterSession.authenticated("GET", "/catalogue/assets/$id/download-url$query", expectedId = owner)
    }

    fun taskTag(owner: String?, key: String?): String? {
        val account = runCatching { java.util.UUID.fromString(owner).toString() }.getOrNull() ?: return null
        val value = key ?: return null
        MobsterMusicFeedApi.contentId(value)?.let { return "native-audio:$account:$it" }
        val id = assetId(value) ?: return null
        return "native-asset:$account:" + (if ("/community/assets/" in value) "asset:" else "post:") + id
    }

    suspend fun enqueueWithFeedback(context: Context, track: PlayerQueueItem, owner: String) {
        try {
            val queued = withContext(Dispatchers.IO) {
                enqueueLock.withLock {
                    check(MobsterSession.accountId.value == owner)
                    // The feed hint may have become stale. Do not enqueue a denied track.
                    val ownedAsset = MobsterCommunityMedia.isReference(track.url)
                    if (ownedAsset) {
                        val grant = ownerGrant(track.url, owner)
                        if (grant.optString("requestedId") != assetId(track.url) ||
                            grant.optString("mimeType") !in assetExtensions) throw Denied()
                    } else if (!MobsterMusicFeedApi.canDownload(track.url, owner)) throw Denied()
                    val account = java.util.UUID.fromString(owner).toString()
                    val root = context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: context.filesDir
                    val directory = File(root, "mobster_jobs/" + java.util.UUID.randomUUID())
                    val manager = WorkManager.getInstance(context)
                    val unique = DownloadWorker.uniqueName(directory.name)
                    val tag = taskTag(account, track.url) ?: error("Invalid track")
                    val history = manager.getWorkInfosByTag(tag).get()
                    if (history.any { !it.state.isFinished } || history.any { paused ->
                            paused.outputData.getString("status") == "paused" &&
                                !DownloadTaskManager.isHidden(context, paused.id) &&
                                DownloadTaskManager.dataFor(paused,context).getString(DownloadWorker.KEY_JOB_DIR)?.let { path ->
                                    val old = runCatching { File(path).canonicalFile }.getOrNull()
                                    old != null && old.parentFile == File(root,"mobster_jobs").canonicalFile &&
                                        runCatching { File(old,"control").readText().trim() }.getOrNull() == "pause"
                                } == true
                        }) {
                        false
                    } else {
                        check(directory.exists() || directory.mkdirs())
                        File(directory, "control").delete()
                        val data = Data.Builder()
                            .putString(DownloadWorker.KEY_URL, track.url)
                            .putString(DownloadWorker.KEY_FORMAT, if (ownedAsset) DownloadWorker.NATIVE_ASSET_FORMAT else DownloadWorker.NATIVE_AUDIO_FORMAT)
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
        catch (_: Exception) { Toast.makeText(context, "Download unavailable", Toast.LENGTH_SHORT).show() }
    }

    private fun checkpoint(directory: File) = AtomicFile(File(directory, "native-transfer.identity"))
    private fun partial(directory: File) = File(directory, "native-transfer.part")

    fun clearPartial(directory: File) {
        partial(directory).delete()
        checkpoint(directory).delete()
    }

    /** Recover verified bytes after a failed publication, without storing any grant URL. */
    fun retainVerified(directory: File, source: File) {
        if (source.isFile && !partial(directory).exists()) source.renameTo(partial(directory))
    }

    suspend fun transfer(key: String, owner: String, title: String, directory: File, control: File,
                         progress: suspend (Int) -> Unit): File {
        val ownedAsset = MobsterCommunityMedia.isReference(key)
        val id = (if (ownedAsset) assetId(key) else MobsterMusicFeedApi.contentId(key)) ?: throw Denied()
        fun checkOwner() {
            if (MobsterSession.accountId.value != owner) throw Denied()
            when (runCatching { control.takeIf { it.exists() }?.readText()?.trim() }.getOrNull()) {
                "cancel" -> throw Denied()
                "pause" -> throw Interrupted()
            }
        }
        val grant = try {
            checkOwner()
            if (ownedAsset) ownerGrant(key, owner) else MobsterMusicFeedApi.downloadGrant(key, owner)
        } catch (e: CancellationException) { throw e }
        catch (e: Interrupted) { throw e }
        catch (e: Denied) { clearPartial(directory); throw e }
        catch (e: AccountError) {
            if (e.status in setOf(400, 401, 403, 404)) { clearPartial(directory); throw Denied() }
            throw Temporary()
        } catch (_: Exception) { throw Temporary() }
        val hash = grant.optString("sha256")
        val ext = (if (ownedAsset) assetExtensions else extensions)[grant.optString("mimeType")]
        val verifiedId = grant.optString(if (ownedAsset) "requestedId" else "contentId")
        val expectedSize = if (ownedAsset) grant.optLong("sizeBytes", -1) else -1L
        if (ext == null || verifiedId != id || (ownedAsset && expectedSize !in 1L..MAX_BYTES) ||
            !hash.matches(Regex("[0-9a-f]{64}")) ||
            grant.optInt("expiresInSeconds") !in 1..300) {
            clearPartial(directory); throw Denied()
        }
        val url = try { URL(grant.getString("downloadUrl")) }
        catch (_: Exception) { clearPartial(directory); throw Denied() }
        if (url.protocol != "https" || url.host.isBlank() || url.userInfo != null || url.ref != null) {
            clearPartial(directory); throw Denied()
        }
        val fileTitle = if (ownedAsset) grant.optString("fileName").substringBeforeLast('.').ifBlank { title } else title
        val safeTitle = fileTitle.map { if (it.isLetterOrDigit() || it in " -_") it else '_' }
            .joinToString("").trim().take(80).ifBlank { "Mobster audio" }
        val temporary = partial(directory)
        val identity = "native-v1:" + owner + ":" + id + ":" + hash + ":" + ext
        val record = checkpoint(directory)
        val output = File(directory, safeTitle + "-" + id.take(8) + "." + ext)
        var http: HttpsURLConnection? = null
        try {
            checkOwner()
            val previous = runCatching {
                record.openRead().use { input ->
                    val bytes = ByteArray(256)
                    val length = input.read(bytes)
                    if (length <= 0 || input.read() != -1) null else String(bytes, 0, length, Charsets.UTF_8)
                }
            }.getOrNull()
            if (previous != identity || temporary.length() > MAX_BYTES) {
                clearPartial(directory)
                if (temporary.exists()) throw IOException("Could not clear old audio bytes")
            }
            if (previous != identity || !record.baseFile.exists()) {
                val stream = record.startWrite()
                try { stream.write(identity.toByteArray(Charsets.UTF_8)); record.finishWrite(stream) }
                catch (e: Exception) { record.failWrite(stream); throw e }
            }

            // Rehash the actual saved prefix, never trust a stored digest or byte count.
            var copied = temporary.length()
            var digest = MessageDigest.getInstance("SHA-256")
            suspend fun hashPrefix() {
                if (copied == 0L) return
                temporary.inputStream().buffered().use { input ->
                    val buffer = ByteArray(256 * 1024)
                    var checked = 0L
                    while (true) {
                        currentCoroutineContext().ensureActive(); checkOwner()
                        val n = input.read(buffer)
                        if (n < 0) break
                        checked += n
                        if (checked > copied) throw Denied()
                        digest.update(buffer, 0, n)
                    }
                    if (checked != copied) throw Denied()
                }
            }
            fun open(offset: Long): HttpsURLConnection {
                val connection = (url.openConnection() as HttpsURLConnection).apply {
                    instanceFollowRedirects = false
                    connectTimeout = 15000
                    readTimeout = 15000
                    useCaches = false
                    setRequestProperty("Accept-Encoding", "identity")
                    if (offset > 0L) setRequestProperty("Range", "bytes=" + offset + "-")
                }
                http = connection
                return connection
            }
            fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it.toInt() and 255) }
            // A fully verified partial can exist after a pause during publication.
            // Hash once for verification; rebuild the digest if bytes are incomplete.
            hashPrefix()
            val complete = copied > 0L && (!ownedAsset || copied == expectedSize) && hex(digest.digest()) == hash
            if (!complete) {
                digest = MessageDigest.getInstance("SHA-256")
                var connection = open(copied)
                var status = connection.responseCode
                if (copied > 0L && status == 416) {
                    connection.disconnect()
                    copied = 0L
                    temporary.outputStream().use { }
                    connection = open(0)
                    status = connection.responseCode
                }
                val total: Long
                if (status == 200) {
                    // Range ignored: start clean, never append a full response.
                    copied = 0L
                    temporary.outputStream().use { }
                    total = connection.contentLengthLong
                    if (total > MAX_BYTES || total == 0L) throw Denied()
                } else if (status == 206 && copied > 0L) {
                    total = NativeAudioRange.totalForResume(
                        connection.getHeaderField("Content-Range"), copied,
                        connection.contentLengthLong, MAX_BYTES) ?: throw Denied()
                    hashPrefix()
                } else if (status in setOf(401, 403, 408, 425, 429) || status in 500..599) {
                    // Obtain a fresh grant on the next WorkManager attempt.
                    throw Temporary()
                } else throw Denied()
                if (ownedAsset && total > 0L && total != expectedSize) throw Denied()
                val encoding = connection.getHeaderField("Content-Encoding")
                if (!encoding.isNullOrBlank() && !encoding.equals("identity", true)) throw Denied()
                var lastPercent = -1
                connection.inputStream.buffered().use { input ->
                    java.io.FileOutputStream(temporary, copied > 0L).buffered().use { out ->
                        val buffer = ByteArray(256 * 1024)
                        while (true) {
                            currentCoroutineContext().ensureActive(); checkOwner()
                            val n = input.read(buffer)
                            if (n < 0) break
                            copied += n
                            if (copied > MAX_BYTES || (total > 0L && copied > total) ||
                                (ownedAsset && copied > expectedSize)) throw Denied()
                            digest.update(buffer, 0, n)
                            out.write(buffer, 0, n)
                            val percent = if (total > 0L) (copied * 100 / total).toInt().coerceIn(0, 99) else 0
                            if (percent != lastPercent) { progress(percent); lastPercent = percent }
                        }
                    }
                }
                checkOwner()
                if (copied <= 0L || (total > 0L && copied != total) ||
                    (ownedAsset && copied != expectedSize)) throw Temporary()
                if (hex(digest.digest()) != hash) throw Denied()
            }
            checkOwner()
            if (output.exists() && !output.delete()) throw IOException("Could not replace temporary audio")
            if (!temporary.renameTo(output)) throw IOException("Could not finalize temporary audio")
            return output
        } catch (e: CancellationException) {
            if (MobsterSession.accountId.value != owner || controlCommand(control) == "cancel") clearPartial(directory)
            throw e
        } catch (e: Interrupted) { throw e }
        catch (e: Denied) { clearPartial(directory); throw e }
        catch (e: Temporary) { throw e }
        catch (_: Exception) {
            // Do not log network exceptions: they may contain a signed URL.
            throw Temporary()
        } finally {
            http?.disconnect()
        }
    }

    private fun controlCommand(control: File): String? =
        runCatching { control.takeIf { it.exists() }?.readText()?.trim() }.getOrNull()
}
