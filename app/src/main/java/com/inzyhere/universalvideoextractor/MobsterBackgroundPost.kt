package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

/** Ordered, account-local metadata only. Never persist grants, media bytes or tokens. */
internal data class PostAttachment(
    val key: String,
    val kind: String,
    val file: MobsterNativeUpload.Selection? = null
) {
    fun encode(): JSONObject = if (file == null) {
        JSONObject().put("contentId", key).put("mediaType", kind)
    } else {
        JSONObject().put("uri", file.uri.toString()).put("name", file.name)
            .put("mime", file.mime).put("bytes", file.bytes).put("key", file.key)
    }

    companion object {
        fun local(file: MobsterNativeUpload.Selection) = PostAttachment(file.key, file.mime.substringBefore('/'), file)

        fun decode(row: JSONObject): PostAttachment {
            if (!row.has("uri")) return PostAttachment(
                UUID.fromString(row.getString("contentId")).toString(), row.getString("mediaType"))
            val file = MobsterNativeUpload.Selection(
                Uri.parse(row.getString("uri")), row.getString("name"), row.getString("mime"),
                row.getLong("bytes"), UUID.fromString(row.getString("key")).toString())
            require(file.uri.scheme == "content" && file.bytes in 1L..1_073_741_824L)
            return local(file)
        }

        fun read(payload: JSONObject): List<PostAttachment> {
            // Old jobs always placed existing assets first. Never infer a missing new array.
            val fields = if (payload.has("orderedAttachments")) listOf("orderedAttachments")
                else listOf("existingAttachments", "localAttachments")
            return fields.flatMap { field ->
                val array = payload.getJSONArray(field)
                List(array.length()) { decode(array.getJSONObject(it)) }
            }
        }
    }
}

internal object MobsterBackgroundPost {
    fun payload(body: String, attachments: List<PostAttachment>, attested: Boolean) =
        JSONObject().put("body", body.trim()).put("attested", attested)
            .put("orderedAttachments", JSONArray(attachments.map { it.encode() }))

    suspend fun submit(
        payload: JSONObject,
        shouldContinue: () -> Boolean,
        upload: suspend (MobsterNativeUpload.Selection, Int, Int) -> JSONObject,
        publish: suspend (JSONObject) -> JSONObject
    ): JSONObject {
        val attachments = PostAttachment.read(payload)
        val kinds = attachments.map { it.kind }
        val body = payload.getString("body").trim()
        MobsterPostMediaPolicy.validateSubmission(body, kinds, attachments.map { it.key })
        val files = attachments.count { it.file != null }
        require(files == 0 || payload.optBoolean("attested"))
        val ids = mutableListOf<String>()
        var index = 0
        for ((position, attachment) in attachments.withIndex()) {
            check(shouldContinue())
            val file = attachment.file
            if (file == null) {
                ids += attachment.key
                continue
            }
            val uploaded = upload(file, index++, files)
            if (uploaded.optString("state") == "rejected")
                return JSONObject().put("state", "rejected").put("failedPosition", position + 1)
            check(uploaded.getString("state") == "verified" &&
                uploaded.getString("publicationState") in setOf("draft", "published"))
            ids += UUID.fromString(uploaded.getString("contentId")).toString()
        }
        MobsterPostMediaPolicy.validateSubmission(body, kinds, ids)
        val request = JSONObject().put("postType", kinds.firstOrNull() ?: "text")
            .put("body", body).put("visibility", "public")
        if (ids.size > 1) request.put("attachmentContentIds", JSONArray(ids))
        else ids.firstOrNull()?.let { request.put("attachmentContentId", it) }
        check(shouldContinue())
        val response = publish(request)
        UUID.fromString(response.getString("postId"))
        if (ids.size > 1) {
            val confirmed = response.getJSONArray("attachmentContentIds")
            check(List(confirmed.length()) { confirmed.getString(it) } == ids)
        } else if (ids.isNotEmpty()) check(response.getString("attachmentContentId") == ids.single())
        return response.put("state", "verified")
    }

    suspend fun process(context: Context, item: MobsterBackgroundUploads.Item,
                        onProgress: (Float) -> Unit, shouldContinue: () -> Boolean): JSONObject {
        check(item.kind == "post")
        val active = { MobsterSession.accountId.value == item.owner && shouldContinue() }
        return submit(item.payload, active, upload = { file, index, count ->
            val title = file.name.substringBeforeLast('.').take(255).ifBlank { "Media" }
            val hash = MobsterBackgroundUploads.fingerprint(context, item, file, active)
            MobsterNativeUpload.upload(context, item.owner, file, title,
                shouldContinue = active, expectedSha256 = hash, postJob = item.id) { fraction ->
                onProgress((index + fraction.coerceIn(0f, 1f)) / (count + 1f))
            }.also { onProgress((index + 1f) / (count + 1f)) }
        }, publish = { request ->
            MobsterSession.authenticated("POST", "/social/posts", request,
                expectedId = item.owner, idempotencyKey = item.id, requestGuard = active)
        })
    }
}
