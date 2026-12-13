package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.URL
import java.security.MessageDigest
import java.util.UUID
import javax.net.ssl.HttpsURLConnection

internal object MobsterNativeUpload {
    const val MAX_BYTES = 100L * 1024 * 1024
    data class Selection(val uri: Uri, val name: String, val mime: String, val bytes: Long,
                         val key: String = UUID.randomUUID().toString())
    private val supported = setOf("image/jpeg", "image/png", "image/gif", "image/webp",
        "video/mp4", "video/webm", "audio/mpeg", "audio/mp3")

    suspend fun inspect(context: Context, uri: Uri): Selection = withContext(Dispatchers.IO) {
        require(uri.scheme == "content")
        val resolver = context.contentResolver
        val mime = resolver.getType(uri)?.lowercase().orEmpty()
        require(mime in supported) { "Choose a JPEG, PNG, GIF, WebP, MP4, WebM or MP3 file." }
        resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)
            ?.use { row ->
                require(row.moveToFirst() && !row.isNull(1)) { "File size is unavailable." }
                val size = row.getLong(1)
                require(size in 1..MAX_BYTES) { "Choose a file up to 100 MiB." }
                val name = row.getString(0).orEmpty().filter { it.code >= 32 }.trim().take(255)
                Selection(uri, name.ifBlank { "Media" }, mime, size)
            } ?: error("Could not read selected file.")
    }

    suspend fun upload(context: Context, owner: String, selection: Selection,
                       onProgress: (Float) -> Unit): JSONObject = withContext(Dispatchers.IO) {
        fun checkOwner() { check(MobsterSession.accountId.value == owner) { "Account changed." } }
        checkOwner()
        val created = MobsterSession.authenticated("POST", "/uploads",
            JSONObject().put("displayName", selection.name).put("declaredMimeType", selection.mime)
                .put("sizeBytes", selection.bytes).put("visibility", "public")
                .put("publishImmediately", true),
            expectedId = owner, idempotencyKey = selection.key)
        if (created.optString("state") == "verified") {
            val id = created.getString("contentId")
            return@withContext MobsterSession.authenticated("GET", "/catalogue/assets/$id", expectedId = owner)
                .put("uploadId", created.getString("uploadId")).put("state", "verified")
        }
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
            val input = context.contentResolver.openInputStream(selection.uri) ?: error("Cannot open file.")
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
        MobsterSession.authenticated("POST", "/uploads/$uploadId/finalize",
            JSONObject().put("sha256", sha).put("publishImmediately", true).put("attested", true),
            expectedId = owner, idempotencyKey = selection.key + "-finalize")
            .also {
                check(it.optString("state") in setOf("verified", "rejected"))
                if (!it.has("uploadId")) it.put("uploadId", uploadId)
            }
    }
}
