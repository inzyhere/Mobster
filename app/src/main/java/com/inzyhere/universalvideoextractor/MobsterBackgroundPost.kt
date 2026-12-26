package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

/** Post submission runs from the same persistent creation queue as media uploads.
 * The stable job ID is also the server idempotency key. New local files use
 * public catalogue uploads (explicitly disclosed and attested in the composer).
 * A post never claims publication until the server confirms it. */
internal object MobsterBackgroundPost {
    internal fun validateMediaKinds(kinds: List<String>): Boolean = MobsterPostMediaPolicy.permits(kinds)

    internal fun localPayload(file: MobsterNativeUpload.Selection): JSONObject =
        JSONObject().put("uri", file.uri.toString()).put("name", file.name)
            .put("mime", file.mime).put("bytes", file.bytes).put("key", file.key)

    suspend fun process(
        context: Context,
        item: MobsterBackgroundUploads.Item,
        onProgress: (Float) -> Unit,
        shouldContinue: () -> Boolean
    ): JSONObject {
        check(item.kind == "post" && MobsterSession.accountId.value == item.owner && shouldContinue())
        val payload = item.payload
        val attachments = payload.optJSONArray("existingAttachments") ?: JSONArray()
        val local = payload.optJSONArray("localAttachments") ?: JSONArray()
        val kinds = List(attachments.length()) { attachments.getJSONObject(it).getString("mediaType") } +
            List(local.length()) { local.getJSONObject(it).getString("mime").substringBefore('/') }
        require(validateMediaKinds(kinds))
        require(local.length() == 0 || payload.optBoolean("attested"))
        val body = payload.optString("body").trim()
        require(body.length <= 10000 && (body.isNotBlank() || kinds.isNotEmpty()))
        val ids = List(attachments.length()) {
            UUID.fromString(attachments.getJSONObject(it).getString("contentId")).toString()
        }.toMutableList()
        for (index in 0 until local.length()) {
            check(shouldContinue() && MobsterSession.accountId.value == item.owner)
            val file = local.getJSONObject(index)
            val selection = MobsterNativeUpload.Selection(
                Uri.parse(file.getString("uri")), file.getString("name"), file.getString("mime"),
                file.getLong("bytes"), UUID.fromString(file.getString("key")).toString())
            require(selection.uri.scheme == "content" && selection.bytes > 0)
            val title = selection.name.substringBeforeLast('.').take(255).ifBlank { "Media" }
            val hash = MobsterBackgroundUploads.fingerprint(context,item,selection,shouldContinue)
            val uploaded = MobsterNativeUpload.upload(context, item.owner, selection, title,
                shouldContinue = shouldContinue, expectedSha256 = hash) { progress ->
                onProgress((index + progress.coerceIn(0f, 1f)) / (local.length() + 1f))
            }
            if (uploaded.optString("state") != "verified" ||
                uploaded.optString("publicationState") != "published") {
                if (uploaded.optString("state") == "rejected")
                    return JSONObject().put("state", "rejected")
                return JSONObject().put("state", "verified")
                    .put("publicationState", uploaded.optString("publicationState", "draft"))
            }
            ids += UUID.fromString(uploaded.getString("contentId")).toString()
            onProgress((index + 1f) / (local.length() + 1f))
        }
        check(shouldContinue() && MobsterSession.accountId.value == item.owner)
        MobsterPostMediaPolicy.validateSubmission(body, kinds, ids)
        val request = JSONObject().put("postType", kinds.firstOrNull() ?: "text")
            .put("body", body).put("visibility", "public")
        if (ids.size > 1) request.put("attachmentContentIds", JSONArray(ids))
        else ids.firstOrNull()?.let { request.put("attachmentContentId", it) }
        val response = MobsterSession.authenticated("POST", "/social/posts", request,
            expectedId = item.owner, idempotencyKey = item.id, requestGuard = shouldContinue)
        if (response.optString("publicationState") == "published" &&
            response.optString("moderationState") == "approved") {
            onProgress(1f)
        }
        // Distinguish a server-confirmed post from an unconfirmed response.
        return response.put("state", "verified")
    }
}
