package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import org.json.JSONObject
import org.json.JSONArray
import java.io.InputStream
import java.net.URL
import java.security.MessageDigest
import java.util.UUID
import javax.net.ssl.HttpsURLConnection

/**
 * Creator-cloud transport only. The caller must persist the upload ID, source
 * permission and SHA-256 across process death. Completion is NOT publication.
 * Do not mount until the server reports a verified creator-cloud upload policy.
 */
internal object MobsterCreatorMultipartUpload {
    private const val ROOT = "/me/storage/uploads"
    private const val BUFFER = 64 * 1024

    private const val TERA_PART = 8 * 1024 * 1024

    private suspend fun hash(context: Context, owner: String, uri: Uri, size: Long, blocks: JSONArray? = null, shouldContinue: () -> Boolean = { true }): ByteArray {
        val digest = MessageDigest.getInstance("SHA-256")
        val partHash = blocks?.let { MessageDigest.getInstance("MD5") }
        var read = 0L
        context.contentResolver.openInputStream(uri)?.use { input ->
            val buffer = ByteArray(BUFFER)
            while (true) {
                currentCoroutineContext().ensureActive()
                check(MobsterSession.accountId.value == owner && shouldContinue())
                val n = input.read(buffer, 0, minOf(BUFFER, TERA_PART - (read % TERA_PART).toInt()))
                if (n < 0) break
                read += n
                check(read <= size) { "Source changed." }
                digest.update(buffer, 0, n)
                if (partHash != null && n > 0) {
                    partHash.update(buffer, 0, n)
                    if (read % TERA_PART == 0L || read == size) {
                        blocks.put(partHash.digest().joinToString("") { "%02x".format(it.toInt() and 255) })
                    }
                }
            }
        } ?: error("Cannot read media.")
        check(read == size) { "Source changed." }
        return digest.digest()
    }

    suspend fun fingerprint(context: Context, owner: String, uri: Uri, size: Long, shouldContinue: () -> Boolean = { true }): ByteArray =
        withContext(Dispatchers.IO) { hash(context, owner, uri, size, shouldContinue = shouldContinue) }

    private suspend fun skipExactly(input: InputStream, bytes: Long, shouldContinue: () -> Boolean) {
        var remaining = bytes
        val buffer = ByteArray(BUFFER)
        while (remaining > 0) {
            currentCoroutineContext().ensureActive()
            check(shouldContinue())
            val n = input.read(buffer, 0, minOf(remaining, buffer.size.toLong()).toInt())
            check(n > 0) { "Source changed." }
            remaining -= n
        }
    }

    suspend fun transfer(
        context: Context, owner: String, uri: Uri, size: Long, mime: String,
        connectionId: String, uploadId: String, expectedHash: ByteArray, terabox: Boolean,
        shouldContinue: () -> Boolean = { true },
        onProgress: (Float) -> Unit,
    ): JSONObject = withContext(Dispatchers.IO) {
        require(uri.scheme == "content" && size > 0 && expectedHash.size == 32)
        require(MobsterSession.accountId.value == owner && shouldContinue())
        val id = UUID.fromString(uploadId).toString()
        val connection = UUID.fromString(connectionId).toString()
        val blocks = if (terabox) JSONArray() else null
        check(MessageDigest.isEqual(expectedHash, hash(context, owner, uri, size, blocks, shouldContinue))) { "Source changed." }
        val root = "$ROOT/$id"
        val state = MobsterSession.authenticated("POST", ROOT, JSONObject()
            .put("uploadId", id).put("connectionId", connection).put("sizeBytes", size)
            .put("mimeType", mime).apply { if (blocks != null) put("blockMd5", blocks) }, expectedId = owner, requestGuard = shouldContinue)
        check(state.getString("uploadId") == id)
        if (state.optString("state") == "completed") return@withContext state
        check(state.optString("state") == "uploading") { "Upload requires recovery." }
        check(state.getLong("sizeBytes") == size)
        val chunk = state.getLong("partSizeBytes")
        val count = state.getInt("partCount")
        check(chunk in (5L * 1024 * 1024)..(5L * 1024 * 1024 * 1024))
        check(count in 1..10000 && count.toLong() == (size - 1) / chunk + 1)
        val completed = mutableSetOf<Int>()
        state.getJSONArray("completedParts").let { parts ->
            repeat(parts.length()) {
                val number = parts.getInt(it)
                check(number in 1..count && completed.add(number))
            }
        }
        var sent = 0L
        context.contentResolver.openInputStream(uri)?.use { input ->
            for (number in 1..count) {
                currentCoroutineContext().ensureActive()
                check(MobsterSession.accountId.value == owner && shouldContinue())
                val length = minOf(chunk, size - sent)
                if (number in completed) {
                    skipExactly(input, length, shouldContinue)
                } else if (terabox) {
                    check(chunk == TERA_PART.toLong())
                    val bytes = ByteArray(length.toInt())
                    var offset = 0
                    while (offset < bytes.size) {
                        currentCoroutineContext().ensureActive()
                        check(shouldContinue())
                        val n = input.read(bytes, offset, minOf(BUFFER, bytes.size - offset))
                        check(n > 0) { "Source changed." }
                        offset += n
                    }
                    val receipt = MobsterSession.authenticated("POST", "$root/chunk",
                        expectedId = owner, chunk = bytes, part = number, requestGuard = shouldContinue)
                    check(receipt.getInt("partNumber") == number && receipt.getLong("sizeBytes") == length)
                } else {
                    val grant = MobsterSession.authenticated("POST", "$root/part",
                        JSONObject().put("partNumber", number), expectedId = owner, requestGuard = shouldContinue)
                    check(grant.getString("method") == "PUT" &&
                        grant.getInt("partNumber") == number &&
                        grant.getLong("offset") == sent &&
                        grant.getLong("sizeBytes") == length)
                    val url = URL(grant.getString("url"))
                    check(url.protocol == "https" && url.userInfo == null && url.ref == null &&
                        url.port in listOf(-1, 443) &&
                        Regex("s3\\.[a-z0-9-]+\\.backblazeb2\\.com").matches(url.host))
                    val headers = grant.getJSONObject("headers")
                    check(headers.length() == 1 && headers.getString("Content-Length").toLongOrNull() == length)
                    val http = url.openConnection() as HttpsURLConnection
                    try {
                        http.instanceFollowRedirects = false
                        http.requestMethod = "PUT"
                        http.doOutput = true
                        http.connectTimeout = 15000
                        http.readTimeout = 30000
                        http.setFixedLengthStreamingMode(length)
                        http.outputStream.use { output ->
                            val buffer = ByteArray(BUFFER)
                            var partSent = 0L
                            while (partSent < length) {
                                currentCoroutineContext().ensureActive()
                                check(MobsterSession.accountId.value == owner && shouldContinue())
                                val n = input.read(buffer, 0, minOf(length-partSent, buffer.size.toLong()).toInt())
                                check(n > 0) { "Source changed." }
                                output.write(buffer, 0, n)
                                partSent += n
                            }
                        }
                        check(http.responseCode in 200..299) { "Storage rejected part." }
                    } finally { http.disconnect() }
                }
                sent += length
                withContext(Dispatchers.Main) { onProgress(sent.toFloat() / size) }
            }
            check(input.read() == -1) { "Source changed." }
        } ?: error("Cannot read media.")
        check(MessageDigest.isEqual(expectedHash, hash(context, owner, uri, size, shouldContinue = shouldContinue))) { "Source changed." }
        check(MobsterSession.accountId.value == owner && shouldContinue())
        MobsterSession.authenticated("POST", "$root/complete", JSONObject(), expectedId = owner, requestGuard = shouldContinue)
            .also { check(it.optString("state") == "completed" && it.optString("publicationState") == "not_published") }
    }

    suspend fun abort(owner: String, uploadId: String): JSONObject =
        MobsterSession.authenticated("POST", "$ROOT/${UUID.fromString(uploadId)}/abort",
            JSONObject(), expectedId = owner)
}
