package com.inzyhere.universalvideoextractor

import android.net.Uri
import kotlinx.coroutines.CancellationException
import org.json.JSONObject
import java.util.UUID

internal object MobsterCommunityMedia {
    private fun prefix() = BuildConfig.MOBSTER_ACCOUNT_API_URL.trimEnd('/') + "/v1/community/media/"
    fun reference(post: String): String = prefix() + UUID.fromString(post).toString()
    fun isReference(url: String): Boolean =
        BuildConfig.MOBSTER_ACCOUNT_API_URL.isNotBlank() && url.startsWith(prefix()) &&
            runCatching { reference(url.removePrefix(prefix())) == url }.getOrDefault(false)

    suspend fun grant(owner: String, post: String): JSONObject {
        val id = UUID.fromString(post).toString()
        val result = MobsterSession.authenticated("POST", "/community/media/$id", expectedId = owner)
        check(MobsterSession.accountId.value == owner && result.getString("postId") == id)
        val url = Uri.parse(result.getString("url"))
        check(url.scheme == "https" && !url.host.isNullOrBlank() && url.userInfo == null && url.fragment == null)
        return result
    }

    suspend fun resolvePlayback(url: String): String {
        return try {
            check(isReference(url))
            val owner = MobsterSession.accountId.value ?: error("Sign in required")
            val media = grant(owner, url.removePrefix(prefix()))
            check(media.getString("mediaType") in setOf("video","audio"))
            JSONObject().put("ok", true).put("url", media.getString("url"))
                .put("mime_type", media.getString("mimeType"))
                .put("provider_id", "mobster").put("mode", "direct")
                .put("http_headers", JSONObject()).toString()
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) {
            JSONObject().put("ok", false).put("error_code","media_unavailable")
                .put("error","This community media is unavailable. Sign in or retry.").toString()
        }
    }
}
