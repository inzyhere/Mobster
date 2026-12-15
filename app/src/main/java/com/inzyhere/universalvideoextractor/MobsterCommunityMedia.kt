package com.inzyhere.universalvideoextractor

import android.net.Uri
import kotlinx.coroutines.CancellationException
import org.json.JSONObject
import java.util.UUID

internal object MobsterCommunityMedia {
    private fun prefix(asset: Boolean = false) = BuildConfig.MOBSTER_ACCOUNT_API_URL.trimEnd('/') +
        if (asset) "/v1/community/assets/" else "/v1/community/media/"
    fun reference(post: String, asset: Boolean = false): String = prefix(asset) + UUID.fromString(post).toString()
    fun isReference(url: String): Boolean =
        BuildConfig.MOBSTER_ACCOUNT_API_URL.isNotBlank() && listOf(false, true).any { asset ->
            url.startsWith(prefix(asset)) &&
                runCatching { reference(url.removePrefix(prefix(asset)), asset) == url }.getOrDefault(false)
        }

    suspend fun grant(owner: String, post: String, asset: Boolean = false,
                      includeThumbnail: Boolean = false, includeCaption: Boolean = false): JSONObject {
        val id = UUID.fromString(post).toString()
        val route = if (asset) "/community/assets/$id" else "/community/media/$id"
        val result = MobsterSession.authenticated("POST",
            route + when {
                includeThumbnail -> "?thumbnail=1"
                includeCaption -> "?caption=1"
                else -> ""
            }, expectedId = owner)
        check(MobsterSession.accountId.value == owner && result.getString(if (asset) "assetId" else "postId") == id)
        val url = Uri.parse(result.getString("url"))
        check(url.scheme == "https" && !url.host.isNullOrBlank() && url.userInfo == null && url.fragment == null)
        return result
    }

    suspend fun resolvePlayback(url: String): String {
        return try {
            check(isReference(url))
            val owner = MobsterSession.accountId.value ?: error("Sign in required")
            val asset = url.startsWith(prefix(true))
            val media = grant(owner, url.removePrefix(prefix(asset)), asset, includeCaption = true)
            check(media.getString("mediaType") in setOf("video","audio"))
            JSONObject().put("ok", true).put("url", media.getString("url"))
                .put("mime_type", media.getString("mimeType"))
                .put("provider_id", "mobster").put("mode", "direct")
                .put("http_headers", JSONObject())
                .put("native_caption", media.optJSONObject("caption")).toString()
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) {
            JSONObject().put("ok", false).put("error_code","media_unavailable")
                .put("error","This community media is unavailable. Sign in or retry.").toString()
        }
    }
}
