package com.inzyhere.universalvideoextractor

import org.json.JSONArray
import org.json.JSONObject

/** Display-only notification history, never a stored live room or authorization grant. */
internal object MobsterNotificationSnapshot {
    const val ROUTE = "notification-inbox"
    private val fields = setOf("id", "actorId", "actorName", "actorUsername", "kind", "postId",
        "commentId", "roomId", "avatarAssetId", "read", "createdAt", "externalDiscussion", "contentTitle", "commentPreview")
    data class Page(val rows: List<JSONObject>, val cursor: String?)
    fun encode(rows: List<JSONObject>, cursor: String?): String? {
        if (rows.size > 100 || (cursor?.length ?: 0) > 2048 || rows.any { it.optString("kind") == "creator_live" || it.optJSONObject("room") != null }) return null
        val safe = rows.map { row -> JSONObject().apply {
            for (field in fields) if (row.has(field) && !row.isNull(field)) {
                val value = row.opt(field)
                if (value is String && value.length <= 1000 || value is Boolean) put(field, value)
            }
        } }
        if (safe.any { it.optString("id").isBlank() || it.optString("actorId").isBlank() }) return null
        return JSONObject().put("items", JSONArray(safe)).put("cursor", cursor ?: JSONObject.NULL).toString()
    }
    fun decode(value: String): Page? = runCatching {
        val data = JSONObject(value)
        val rows = data.getJSONArray("items")
        Page(List(rows.length()) { rows.getJSONObject(it) }, data.optString("cursor").takeUnless {
            data.isNull("cursor") || it.isBlank() })
    }.getOrNull()
}
