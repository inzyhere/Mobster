package com.inzyhere.universalvideoextractor

import org.json.JSONObject

/** Public presentation fields of the signed-in user's own profile only.
 * Never store email, phone, session credentials, privileges, signed URLs or photo drafts. */
internal object MobsterProfileSnapshot {
    const val OWN_ROUTE = "own-profile-header"
    fun validator(value:String?):String?=value?.takeIf { it.matches(Regex("\"[0-9a-f]{64}\"")) }
    private val strings = mapOf("displayName" to 160, "username" to 64, "bio" to 1000, "avatarAssetId" to 128)
    private val counts = setOf("publishedCount", "followerCount", "followingCount")
    fun encode(profile: JSONObject): String? {
        if (profile.opt("displayName") !is String || profile.opt("username") !is String) return null
        return JSONObject().apply {
            for ((field, limit) in strings) {
                val value = profile.opt(field)
                if (value is String && value.length <= limit &&
                    (field != "avatarAssetId" || value.matches(Regex("[A-Za-z0-9_-]{1,128}")))) put(field, value)
                else if (field == "avatarAssetId" && profile.isNull(field)) put(field, JSONObject.NULL)
            }
            validator(profile.optString("_etag"))?.let { put("_etag",it) }
            for (field in counts) if (profile.has(field) && !profile.isNull(field)) {
                val number = profile.optLong(field, -1)
                if (number >= 0) put(field, number)
            }
        }.toString()
    }
    fun decode(value: String): JSONObject? = runCatching { JSONObject(value) }.getOrNull()
}
