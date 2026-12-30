package com.inzyhere.universalvideoextractor

import android.net.Uri
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject
import java.util.UUID

internal fun communityGrantMatches(expectedId: String, asset: Boolean, expectedPosition: Int,
                                   returnedId: String, returnedPosition: Int?): Boolean =
    expectedPosition in 0..9 && expectedId == returnedId &&
        (if (asset) expectedPosition == 0 else returnedPosition == expectedPosition)

internal object MobsterCommunityMedia {
    private fun prefix(asset: Boolean = false) = BuildConfig.MOBSTER_ACCOUNT_API_URL.trimEnd('/') +
        if (asset) "/v1/community/assets/" else "/v1/community/media/"
    fun reference(post: String, asset: Boolean = false): String = prefix(asset) + UUID.fromString(post).toString()
    fun isReference(url: String): Boolean =
        BuildConfig.MOBSTER_ACCOUNT_API_URL.isNotBlank() && listOf(false, true).any { asset ->
            url.startsWith(prefix(asset)) &&
                runCatching { reference(url.removePrefix(prefix(asset)), asset) == url }.getOrDefault(false)
        }

    const val AUTO_QUALITY = -1
    const val HLS_MIME = "application/vnd.apple.mpegurl"

    fun isAdaptiveUri(uri: Uri): Boolean {
        val base = Uri.parse(BuildConfig.MOBSTER_ACCOUNT_API_URL.trimEnd('/'))
        return base.scheme == "https" && uri.scheme == "https" &&
            uri.host != null && uri.host.equals(base.host, ignoreCase = true) &&
            uri.port == base.port && uri.userInfo == null && uri.fragment == null &&
            uri.encodedPath.orEmpty().startsWith("/v1/media/hls/")
    }

    private fun adaptiveUrl(media: JSONObject): String? {
        val adaptive = media.optJSONObject("adaptive") ?: return null
        val url = adaptive.optString("url")
        val uri = Uri.parse(url)
        return url.takeIf { it.length <= 4096 && adaptive.optString("mimeType") == HLS_MIME &&
            adaptive.optInt("expiresInSeconds") in 1..300 && isAdaptiveUri(uri) &&
            uri.encodedPath.orEmpty().endsWith("/master.m3u8") && uri.encodedQuery == null }
    }

    suspend fun grant(owner: String, post: String, asset: Boolean = false,
                      includeThumbnail: Boolean = false, includeCaption: Boolean = false, includeQualities: Boolean = false,
                      quality: Int? = null, position: Int = 0): JSONObject {
        val generation = MobsterSession.sessionGeneration.value
        val id = UUID.fromString(post).toString()
        require(position in 0..9 && (!asset || position == 0))
        val route = if (asset) "/community/assets/$id" else "/community/media/$id" + if (position == 0) "" else "/$position"
        val result = MobsterSession.authenticated("POST",
            route + when {
                quality == AUTO_QUALITY -> "?adaptive=1"
                quality != null -> "?quality=$quality"
                includeQualities -> "?qualities=1"
                includeThumbnail -> "?thumbnail=1"
                includeCaption -> "?caption=1"
                else -> ""
            }, expectedId = owner, requestGuard = { MobsterSession.sessionGeneration.value == generation })
        check(MobsterSession.sessionGeneration.value == generation &&
            MobsterSession.accountId.value == owner && communityGrantMatches(id, asset, position,
                result.optString(if (asset) "assetId" else "postId"),
                if (result.has("position")) result.optInt("position", -1) else null))
        val url = Uri.parse(result.getString("url"))
        check(url.scheme == "https" && !url.host.isNullOrBlank() && url.userInfo == null && url.fragment == null)
        return result.put("native_session_generation", generation)
    }

    // Preview grants are short-lived, memory-only and scoped to the authenticated
    // session and relevant server revision. Playback and download always reauthorize.
    private data class PreviewKey(val owner: String, val generation: Long, val revision: Long,
        val id: String, val asset: Boolean, val thumbnail: Boolean, val position: Int)
    private data class PreviewEntry(val json: String, val deadline: Long)
    private val previews = android.util.LruCache<PreviewKey, PreviewEntry>(128)
    private val previewLocks = Array(8) { kotlinx.coroutines.sync.Mutex() }
    private fun previewRevision(owner: String): Long = MobsterRealtime.view.value.let { view ->
        if (view.matchesCurrent(owner)) listOf("content", "profile", "relationships").maxOf { view.revisions[it] ?: 0L }
        else 0L
    }
    suspend fun previewGrant(owner: String, post: String, asset: Boolean = false,
                             includeThumbnail: Boolean = false, position: Int = 0): JSONObject {
        val generation = MobsterSession.sessionGeneration.value
        val key = PreviewKey(owner, generation, previewRevision(owner), UUID.fromString(post).toString(),
            asset, includeThumbnail, position)
        val lock = previewLocks[(key.hashCode() and Int.MAX_VALUE) % previewLocks.size]
        return lock.withLock {
            fun current() = MobsterSession.accountId.value == owner &&
                MobsterSession.sessionGeneration.value == generation && previewRevision(owner) == key.revision
            check(current())
            val started = android.os.SystemClock.elapsedRealtime()
            previews.get(key)?.takeIf { it.deadline > started }?.let { return@withLock JSONObject(it.json) }
            val result = grant(owner, post, asset, includeThumbnail = includeThumbnail, position = position)
            check(current())
            val ttl = result.optInt("expiresInSeconds", 0).coerceIn(0, 30) * 1000L
            if (ttl > 0 && !MobsterPrivateMedia.isGateway(result.optString("url")))
                previews.put(key, PreviewEntry(result.toString(), started + ttl))
            result
        }
    }

    suspend fun qualities(url: String): List<Int> {
        check(isReference(url))
        val owner = MobsterSession.accountId.value ?: error("Sign in required")
        val asset = url.startsWith(prefix(true))
        val media = grant(owner, url.removePrefix(prefix(asset)), asset, includeQualities = true)
        val options = media.optJSONArray("qualityOptions")
        val tiers = (0 until minOf(options?.length() ?: 0, 6)).mapNotNull { index ->
            val item = options?.optJSONObject(index) ?: return@mapNotNull null
            val tier = item.optInt("quality")
            tier.takeIf { it in setOf(144,240,360,480,720,1080) &&
                minOf(item.optInt("width"),item.optInt("height")) == it }
        }.distinct().sortedDescending()
        return (if (adaptiveUrl(media) != null) listOf(AUTO_QUALITY) else emptyList()) + tiers
    }

    suspend fun resolvePlayback(url: String, quality: Int? = null): String {
        return try {
            check(isReference(url))
            val owner = MobsterSession.accountId.value ?: error("Sign in required")
            val asset = url.startsWith(prefix(true))
            val requested = quality ?: AUTO_QUALITY
            val grantStartedMs = android.os.SystemClock.elapsedRealtime()
            val media = grant(owner, url.removePrefix(prefix(asset)), asset, includeCaption = true, quality = requested)
            check(media.getString("mediaType") in setOf("video","audio"))
            val adaptive = if (requested == AUTO_QUALITY && media.optString("mediaType") == "video")
                adaptiveUrl(media) else null
            JSONObject().put("ok", true).put("url", adaptive ?: media.getString("url"))
                .put("mime_type", if (adaptive != null) HLS_MIME else media.getString("mimeType"))
                .put("provider_id", "mobster").put("mode", if (adaptive != null) "hls" else "direct")
                .put("native_session_generation", media.getLong("native_session_generation"))
                .put("native_hls_ttl_seconds", if (adaptive != null)
                    media.getJSONObject("adaptive").getInt("expiresInSeconds") else 0)
                .put("native_hls_deadline_ms", if (adaptive != null) grantStartedMs +
                    media.getJSONObject("adaptive").getInt("expiresInSeconds") * 1000L else 0L)
                .put("http_headers", JSONObject())
                .put("native_caption", media.optJSONObject("caption"))
                .put("selected_quality", if (adaptive != null) AUTO_QUALITY else media.optInt("selectedQuality",0)).toString()
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) {
            JSONObject().put("ok", false).put("error_code","media_unavailable")
                .put("error","This community media is unavailable. Sign in or retry.").toString()
        }
    }
}
