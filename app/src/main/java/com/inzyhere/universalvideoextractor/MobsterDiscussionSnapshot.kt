package com.inzyhere.universalvideoextractor

import org.json.JSONArray
import org.json.JSONObject

/** A short-lived, authorized presentation projection; never retained across process death.
 * Delivery URLs, private pending comments and authorization headers are excluded. */
internal object MobsterDiscussionSnapshot {
    data class Page(val rows: List<JSONObject>, val cursor: String?)
    private val idPattern = Regex("[A-Za-z0-9_-]{1,160}")
    private val idFields = setOf("commentId", "authorId", "parentId", "avatarAssetId")
    private val textFields = mapOf("authorName" to 160, "username" to 64, "body" to 2000, "createdAt" to 64)
    private val countFields = setOf("likeCount", "replyCount", "pendingReplyCount")
    private fun opaqueId(value: String) = value.takeIf { it.matches(idPattern) }

    fun encode(rows: List<JSONObject>, cursor: String?): String? {
        if (rows.size > 80 || (cursor?.length ?: 0) > 2048) return null
        val projected = JSONArray()
        for (row in rows) {
            if (row.optString("state") != "approved" || opaqueId(row.optString("commentId")) == null ||
                opaqueId(row.optString("authorId")) == null) return null
            val safe = JSONObject().put("state", "approved")
            for (field in idFields) {
                val value = row.optString(field)
                if (!row.isNull(field) && value.isNotEmpty()) {
                    if (opaqueId(value) == null) return null
                    safe.put(field, value)
                } else safe.put(field, JSONObject.NULL)
            }
            for ((field, limit) in textFields) if (!row.isNull(field)) {
                val value = row.opt(field)
                if (value !is String || value.length > limit) return null
                safe.put(field, value)
            }
            for (field in countFields) if (!row.isNull(field)) {
                val number = row.optLong(field, -1)
                if (number < 0) return null
                safe.put(field, number)
            }
            if (row.opt("liked") is Boolean) safe.put("liked", row.getBoolean("liked"))
            row.optJSONObject("attachment")?.let { attachment ->
                val asset = opaqueId(attachment.optString("assetId")) ?: return null
                val mime = attachment.optString("mimeType")
                if (mime.isNotEmpty() && !mime.matches(Regex("image/[a-zA-Z0-9.+-]{1,40}"))) return null
                val safeAttachment = JSONObject().put("assetId", asset).put("mimeType", mime)
                if (attachment.optString("source") == "comment_gallery") safeAttachment.put("source", "comment_gallery")
                safe.put("attachment", safeAttachment)
            }
            row.optJSONObject("gif")?.let { gif ->
                val provider = opaqueId(gif.optString("provider")) ?: return null
                val id = opaqueId(gif.optString("id")) ?: return null
                safe.put("gif", JSONObject().put("provider", provider).put("id", id))
            }
            projected.put(safe)
        }
        return JSONObject().put("items", projected).put("cursor", cursor ?: JSONObject.NULL).toString()
    }

    fun decode(value: String): Page? = runCatching {
        val data = JSONObject(value)
        val items = data.getJSONArray("items")
        Page(List(items.length()) { items.getJSONObject(it) }, data.optString("cursor").takeUnless {
            data.isNull("cursor") || it.isBlank()
        })
    }.getOrNull()
}
