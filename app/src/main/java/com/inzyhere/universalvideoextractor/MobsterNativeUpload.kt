package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.InputStream
import java.net.URL
import java.security.MessageDigest
import java.util.UUID
import javax.net.ssl.HttpsURLConnection

internal object MobsterNativeUpload {
    data class Selection(val uri: Uri, val name: String, val mime: String, val bytes: Long,
                         val key: String = UUID.randomUUID().toString())

    suspend fun inspect(context: Context, uri: Uri, maxBytes: Long): Selection = withContext(Dispatchers.IO) {
        require(uri.scheme == "content")
        val resolver = context.contentResolver
        val declared = resolver.getType(uri)
        resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)
            ?.use { row ->
                require(row.moveToFirst() && !row.isNull(1)) { "File size is unavailable." }
                val size = row.getLong(1)
                val name = row.getString(0).orEmpty().filter { it.code >= 32 }.trim().take(255)
                require(size in 1..maxBytes) {
                    name.ifBlank { "File" } + " exceeds the available upload limit of " +
                        android.text.format.Formatter.formatFileSize(context, maxBytes) + "."
                }
                val mime = MobsterUploadFormats.resolve(declared, name)
                    ?: throw IllegalArgumentException("Unsupported media format: " + name.ifBlank { "file" })
                Selection(uri, name.ifBlank { "Media" }, mime, size)
            } ?: error("Could not read selected file.")
    }

    suspend fun upload(context: Context, owner: String, selection: Selection, title: String = selection.name, customPoster: ByteArray? = null,
                       shouldContinue: () -> Boolean = { true },
                       expectedSha256: String? = null,
                       postJob: String? = null,
                       automaticPoster: ByteArray? = null,
                       onProgress: (Float) -> Unit): JSONObject =
        uploadSource(context, owner, selection, title, customPoster, shouldContinue, expectedSha256,
            postJob, onProgress, profileAvatar = false, automaticPoster = automaticPoster) {
            context.contentResolver.openInputStream(selection.uri) ?: error("Cannot open file.")
        }

    /** JPEG is already cropped/re-encoded by the profile photo picker. An explicit
     *  public/rights confirmation at the caller is required before this operation. */
    suspend fun uploadAvatar(context: Context, owner: String, encoded: ByteArray, operationId: String,
                             shouldContinue: () -> Boolean): JSONObject {
        require(encoded.size in 4..(45 * 1024))
        require(encoded[0] == 0xff.toByte() && encoded[1] == 0xd8.toByte() &&
            encoded[2] == 0xff.toByte()) { "Profile photo must be JPEG." }
        val bytes = encoded.copyOf()
        val hash = MessageDigest.getInstance("SHA-256").digest(bytes)
            .joinToString("") { "%02x".format(it.toInt() and 255) }
        val source = Selection(Uri.EMPTY, "Profile photo.jpg", "image/jpeg", bytes.size.toLong(),
            UUID.fromString(operationId).toString())
        return uploadSource(context, owner, source, "Profile photo", null, shouldContinue, hash,
            null, {}, profileAvatar = true) { ByteArrayInputStream(bytes) }
    }

    private suspend fun uploadSource(context: Context, owner: String, selection: Selection, title: String,
                       customPoster: ByteArray?, shouldContinue: () -> Boolean, expectedSha256: String?,
                       postJob: String?, onProgress: (Float) -> Unit, profileAvatar: Boolean, automaticPoster: ByteArray? = null, openSource: () -> InputStream): JSONObject =
        withContext(Dispatchers.IO) {
        fun checkOwner() { check(MobsterSession.accountId.value == owner && shouldContinue()) { "Upload no longer active." } }
        checkOwner()
        require(title.isNotBlank() && title.length <= 255 && title.none { it.code < 32 })
        require(customPoster == null || selection.mime.startsWith("video/") || selection.mime.startsWith("audio/"))
        require(automaticPoster == null || (customPoster == null && selection.mime.startsWith("video/") &&
            !profileAvatar && postJob == null))
        var requestKey = UUID.nameUUIDFromBytes((selection.key + ":" + title + ":" +
            MobsterUploadPoster.encoded(customPoster).orEmpty()).toByteArray(Charsets.UTF_8)).toString()
        suspend fun createSession() = MobsterSession.authenticated("POST", "/uploads",
            JSONObject().put("displayName", title).put("declaredMimeType", selection.mime)
                .put("sizeBytes", selection.bytes).put("visibility", if (profileAvatar) "private" else "public")
                .put("publishImmediately", true).apply { if (profileAvatar) put("profileAvatar", true) },
            expectedId = owner, idempotencyKey = requestKey, requestGuard = shouldContinue)
        // A dead transfer session cannot be resumed. Follow a deterministic key
        // chain only after the API confirms expiry. A timeout always retries the
        // same key, including after process death.
        var renewals = 0
        var created: JSONObject
        while (true) {
            try {
                created = createSession()
                break
            } catch (failure: AccountError) {
                if (postJob == null || failure.status != 410 || renewals++ >= 7) throw failure
                checkOwner()
                requestKey = UUID.nameUUIDFromBytes("$postJob:$requestKey".toByteArray()).toString()
            }
        }
        if (created.optString("state") == "verified") {
            val id = created.getString("contentId")
            return@withContext MobsterSession.authenticated("GET", "/catalogue/assets/$id", expectedId = owner, requestGuard = shouldContinue)
                .put("uploadId", created.getString("uploadId")).put("state", "verified")
        }
        // A rejected/aborted avatar session is terminal. Return the known state
        // so the caller can renew rather than looping on its old pending key.
        if (profileAvatar && created.optString("state") in setOf("rejected", "aborted"))
            return@withContext created
        check(created.optString("state") in setOf("created", "uploading"))
        val uploadId = UUID.fromString(created.getString("uploadId")).toString()
        val transfer = created.getJSONObject("transfer")
        check(transfer.getString("method") == "PUT")
        val url = URL(transfer.getString("url"))
        check(url.protocol == "https" && url.userInfo == null && url.ref == null && url.host.isNotBlank())
        val http = url.openConnection() as HttpsURLConnection
        val digest = MessageDigest.getInstance("SHA-256")
        var sent = 0L
        try {
            http.instanceFollowRedirects = false
            http.requestMethod = "PUT"
            http.doOutput = true
            http.connectTimeout = 15000
            http.readTimeout = 30000
            http.setFixedLengthStreamingMode(selection.bytes)
            // Only known safe transfer headers; never forward Mobster bearer tokens.
            val headers = transfer.optJSONObject("headers") ?: JSONObject()
            val names = headers.keys()
            while (names.hasNext()) {
                val name = names.next()
                if (name.equals("Content-Length", true)) {
                    check(headers.getString(name).toLongOrNull() == selection.bytes)
                    // Fixed-length streaming emits the signed Content-Length.
                    continue
                }
                check(name.equals("Content-Type", true) || name.equals("Content-MD5", true) ||
                    name.equals("x-amz-checksum-sha256", true))
                val value = headers.getString(name)
                check(value.none { it == '\r' || it == '\n' })
                http.setRequestProperty(name, value)
            }
            checkOwner()
            val input = openSource()
            input.use { source ->
                http.outputStream.use { output ->
                    val buffer = ByteArray(64 * 1024)
                    var lastProgress = 0L
                    while (sent < selection.bytes) {
                        currentCoroutineContext().ensureActive()
                        checkOwner()
                        val n = source.read(buffer, 0, minOf(buffer.size.toLong(), selection.bytes - sent).toInt())
                        check(n > 0) { "File changed during upload." }
                        output.write(buffer, 0, n)
                        digest.update(buffer, 0, n)
                        sent += n
                        if (sent - lastProgress >= 512 * 1024 || sent == selection.bytes) {
                            lastProgress = sent
                            withContext(Dispatchers.Main) { onProgress(sent.toFloat() / selection.bytes) }
                        }
                    }
                    check(source.read() == -1) { "File changed during upload." }
                }
            }
            check(http.responseCode in 200..299) { "Storage did not accept the file." }
        } finally { http.disconnect() }
        currentCoroutineContext().ensureActive()
        checkOwner()
        val sha = digest.digest().joinToString("") { "%02x".format(it.toInt() and 255) }
        check(expectedSha256 == null || expectedSha256 == sha) { "Original media changed; publication stopped." }
        MobsterSession.authenticated("POST", "/uploads/$uploadId/finalize",
            JSONObject().put("sha256", sha).put("postJob", postJob).put("publishImmediately", true).put("attested", true)
                .apply { if (profileAvatar) put("profileAvatar", true) }
                .withVideoMetadata(context, selection.uri, selection.mime)
                .withCustomPoster(customPoster)
                .apply { MobsterUploadPoster.encoded(automaticPoster)?.let { put("automaticThumbnail", it) } },
            expectedId = owner, idempotencyKey = requestKey + "-finalize", requestGuard = shouldContinue)
            .also {
                check(it.optString("state") in setOf("verified", "rejected"))
                if (!it.has("uploadId")) it.put("uploadId", uploadId)
            }
    }
}

/** Read only local metadata. A recovered transfer may no longer have URI access. */
internal fun JSONObject.withVideoMetadata(context: Context, uri: Uri, mime: String): JSONObject {
    if (!mime.startsWith("video/")) return this
    val reader = android.media.MediaMetadataRetriever()
    try {
        reader.setDataSource(context, uri)
        fun number(key: Int) = reader.extractMetadata(key)?.toIntOrNull() ?: 0
        val rotation = number(android.media.MediaMetadataRetriever.METADATA_KEY_VIDEO_ROTATION)
        val rotated = rotation == 90 || rotation == 270
        val width = number(android.media.MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH)
        val height = number(android.media.MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT)
        val duration = number(android.media.MediaMetadataRetriever.METADATA_KEY_DURATION)
        if (duration in 1..604800000 && width in 1..16384 && height in 1..16384)
            put("videoMetadata", JSONObject().put("durationMs", duration)
                .put("width", if (rotated) height else width).put("height", if (rotated) width else height))
    } catch (_: Exception) { /* Upload remains eligible as a regular video. */ }
    finally { reader.release() }
    return this
}
