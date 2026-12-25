package com.inzyhere.universalvideoextractor

import org.json.JSONObject

/** Never transmit native account credentials to a separate search host. */
internal object MobsterSearchAccountApi {
    data class History(val enabled: Boolean, val queries: List<String>)
    fun sameOrigin(search: String, account: String): Boolean {
        fun canonical(raw: String): java.net.URI? = runCatching {
            java.net.URI(raw.trim().trimEnd('/')).takeIf {
                it.scheme == "https" && !it.host.isNullOrBlank() && it.userInfo == null &&
                    it.port in setOf(-1,443) && it.rawPath.isNullOrEmpty() &&
                    it.rawQuery == null && it.rawFragment == null
            }
        }.getOrNull()
        val a = canonical(search) ?: return false
        val b = canonical(account) ?: return false
        return a.host.equals(b.host, ignoreCase = true)
    }
    fun available(owner: String?): Boolean = owner != null &&
        sameOrigin(BuildConfig.MOBSTER_SEARCH_API_BASE_URL, BuildConfig.MOBSTER_ACCOUNT_API_URL)

    suspend fun search(owner: String, path: String): JSONObject {
        check(available(owner) && MobsterSession.accountId.value == owner)
        require(path.startsWith("/search?"))
        val result = MobsterSession.authenticated("GET", path, expectedId = owner)
        check(MobsterSession.accountId.value == owner)
        return result
    }

    suspend fun history(owner: String, action: String? = null, query: String? = null): History {
        check(available(owner) && MobsterSession.accountId.value == owner)
        require(action == null || action in setOf("clear","record","remove"))
        require((action == "record" || action == "remove") == (query != null))
        val body = action?.let { JSONObject().put("action", it).apply {
            query?.let { put("query", it) }
        } }
        val result = MobsterSession.authenticated(if (body == null) "GET" else "POST",
            "/search/history", body, expectedId = owner)
        check(MobsterSession.accountId.value == owner)
        require(result.opt("enabled") is Boolean)
        val enabled = result.getBoolean("enabled")
        val rows = result.getJSONArray("queries")
        require(rows.length() <= 30)
        return History(enabled, if (enabled) (0 until rows.length()).mapNotNull {
            rows.optString(it).takeIf { q -> q.isNotBlank() && q.length <= 512 }
        } else emptyList())
    }
}
