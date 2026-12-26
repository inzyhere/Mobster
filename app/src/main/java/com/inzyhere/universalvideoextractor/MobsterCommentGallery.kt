package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import android.util.Base64
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.util.UUID

/** A bounded in-memory snapshot of one explicitly selected comment image.
 * It is never copied to shared storage or submitted to the catalogue upload API.
 */
internal object MobsterCommentGallery {
    const val MAX_BYTES = 5 * 1024 * 1024
    val imageTypes = setOf("image/jpeg", "image/png", "image/webp")
    val gifTypes = setOf("image/gif")

    class Selection(val mime: String, val bytes: ByteArray,
                    val key: String = UUID.randomUUID().toString())

    internal fun readBounded(source: InputStream, checkActive: () -> Unit = {}): ByteArray {
        val output = ByteArrayOutputStream()
        val buffer = ByteArray(32 * 1024)
        while (true) {
            checkActive()
            val count = source.read(buffer)
            if (count == -1) break
            require(count > 0 && count <= MAX_BYTES - output.size()) { "Image is too large." }
            output.write(buffer, 0, count)
        }
        require(output.size() > 0) { "Image is empty." }
        return output.toByteArray()
    }

    suspend fun select(context: Context, uri: Uri, allowed: Set<String>): Selection =
        withContext(Dispatchers.IO) {
            require(uri.scheme == "content")
            val resolver = context.contentResolver
            val mime = resolver.getType(uri)?.lowercase().orEmpty()
            require(mime in allowed && mime in imageTypes + gifTypes) { "Unsupported image format." }
            val job = currentCoroutineContext()
            val bytes = resolver.openInputStream(uri)?.use {
                readBounded(it) { job.ensureActive() }
            } ?: error("Could not open image.")
            // Read dimensions without allocating a full bitmap for the draft preview.
            val options = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
            android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options)
            require(options.outWidth in 1..4096 && options.outHeight in 1..4096 &&
                options.outMimeType == mime) { "Invalid image dimensions or format." }
            Selection(mime, bytes)
        }

    suspend fun send(owner: String, post: String, commentId: String, parent: String?,
                     caption: String, selected: Selection, replyToId: String? = null): JSONObject = withContext(Dispatchers.IO) {
        check(MobsterSession.accountId.value == owner)
        val payload = JSONObject().put("postId", post).put("commentId", commentId)
            .put("body", caption).put("parentId", parent).put("replyToId", replyToId).put("mimeType", selected.mime)
            .put("data", Base64.encodeToString(selected.bytes, Base64.NO_WRAP))
        MobsterSession.authenticated("POST", "/community/comment-media", payload, expectedId = owner)
    }
}
