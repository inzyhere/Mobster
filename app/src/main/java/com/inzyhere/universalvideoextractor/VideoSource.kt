package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.source.MergingMediaSource
import org.json.JSONObject

/** Resolved transport data lives only until submission. The page remains the queue identity. */
internal class VideoSource(
    val page: String,
    val title: String,
    val artwork: String,
    val catalog: CatalogContentContext?,
    val mime: String,
    val stream: String,
    val headers: Map<String, String>,
    val video: String,
    val videoHeaders: Map<String, String>,
    val audio: String,
    val audioHeaders: Map<String, String>,
    val subtitles: List<MediaItem.SubtitleConfiguration>,
    val nativeSessionGeneration: Long? = null,
    val nativeHlsDeadlineMs: Long? = null
) {
    val separate = video.isNotBlank() && audio.isNotBlank()

    fun descriptor(): String = JSONObject().apply {
        put("page_url", page)
        put("content_context", catalog?.toJson())
        if (separate) {
            put("video_url", video)
            put("audio_url", audio)
            put("video_headers", JSONObject(videoHeaders))
            put("audio_headers", JSONObject(audioHeaders))
        } else {
            put("stream_url", stream)
            put("headers", JSONObject(headers))
        }
    }.toString()
}

@UnstableApi
internal fun MobsterPlaybackService.LocalBinder.submitVideo(
    context: Context, source: VideoSource, forceSourceReplacement: Boolean = false,
    startPositionMs: Long? = null, startPlaying: Boolean = true, resumeSavedPosition: Boolean = true
) {
    with(source) {
        if (MediaPlaybackCache.isAccountScoped(page))
            check(nativeSessionGeneration == MobsterSession.sessionGeneration.value) { "Playback account changed" }
        val uri = if (separate) video else stream
        val item = MediaItem.Builder().setMediaId(page).setUri(uri)
            .setMimeType(MobsterInstantPlaybackEngine.inferMimeType(uri, mime))
            .setMediaMetadata(MediaMetadata.Builder().setTitle(title).setDisplayTitle(title)
                .setArtworkUri(artwork.takeIf { it.startsWith("https://") || it.startsWith("http://") }
                    ?.let(Uri::parse)).build())
            .setSubtitleConfigurations(subtitles).build()
        val primary = MediaPlaybackCache.mediaSourceFactory(context.applicationContext,
            if (separate) videoHeaders else headers, playbackIdentity = page,
            sessionGeneration = nativeSessionGeneration, nativeHlsDeadlineMs = nativeHlsDeadlineMs).createMediaSource(item)
        val media = if (separate) {
            val sound = MediaPlaybackCache.mediaSourceFactory(context.applicationContext, audioHeaders, playbackIdentity = page,
                sessionGeneration = nativeSessionGeneration, nativeHlsDeadlineMs = nativeHlsDeadlineMs)
                .createMediaSource(MediaItem.fromUri(audio))
            MergingMediaSource(true, primary, sound)
        } else primary
        play(media, page, descriptor(), item, forceSourceReplacement,
            startPositionMs, startPlaying, resumeSavedPosition, nativeSessionGeneration)
    }
}

/** Identity of a prepared transport, not just the visible primary MediaItem URI.
 * Kept in memory; never log the fingerprint inputs or signed URLs.
 */
internal fun mobsterTransportFingerprint(payload: JSONObject): String? {
    val video = payload.optString("video_url")
    val audio = payload.optString("audio_url")
    val separate = video.isNotBlank() && audio.isNotBlank()
    val primary = if (separate) video else payload.optString("url").ifBlank { payload.optString("stream_url") }
    if (primary.isBlank()) return null
    fun canonicalHeaders(name: String, fallback: String? = null): JSONObject {
        val raw = payload.optJSONObject(name)?.takeIf { it.length() > 0 }
            ?: fallback?.let(payload::optJSONObject) ?: JSONObject()
        return JSONObject().apply {
            raw.keys().asSequence().sorted().forEach { key -> put(key, raw.optString(key)) }
        }
    }
    val identity = JSONObject().apply {
        put("primary", primary)
        put("separate", separate)
        if (separate) {
            put("audio", audio)
            put("video_headers", canonicalHeaders("video_headers"))
            put("audio_headers", canonicalHeaders("audio_headers"))
        } else {
            put("headers", canonicalHeaders("http_headers", "headers"))
        }
    }
    return java.security.MessageDigest.getInstance("SHA-256")
        .digest(identity.toString().toByteArray(Charsets.UTF_8))
        .joinToString("") { "%02x".format(it) }
}

internal fun mobsterCanReusePreload(
    existingFingerprint: String?, requestedFingerprint: String?,
    expiresAtMs: Long, nowMs: Long, forceRefresh: Boolean
): Boolean = !forceRefresh && existingFingerprint != null &&
    existingFingerprint == requestedFingerprint && expiresAtMs > nowMs
