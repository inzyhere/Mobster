package com.inzyhere.universalvideoextractor

import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.PlaybackException
import androidx.media3.datasource.HttpDataSource
import org.json.JSONObject

/** Shared by foreground selections and next-track preloading. */
internal object MobsterAudioStream {
    fun normalize(resolved: JSONObject) {
        if (resolved.optString("audio_url").isNotBlank()) return
        val url = resolved.optString("url")
        val mime = resolved.optString("mime_type")
        if ((resolved.optString("mode") == "audio" || mime.startsWith("audio/")) &&
            (url.startsWith("https://") || url.startsWith("http://"))) {
            resolved.put("audio_url", url)
        }
    }

    fun mediaItem(resolved: JSONObject, playbackKey: String): MediaItem {
        val url = resolved.getString("audio_url")
        val declared = resolved.optString("mime_type")
        // A signed HLS playlist may have neither a file extension nor a MIME
        // query parameter. Without the extractor hint Media3 opens it as a file.
        val mime = MobsterInstantPlaybackEngine.inferMimeType(url, declared)
            ?: declared.takeIf { it.startsWith("audio/") }
        return MediaItem.Builder().setMediaId(playbackKey).setUri(url).setMimeType(mime)
            .setMediaMetadata(MediaMetadata.Builder()
                .setTitle(resolved.optString("title")).setArtist(resolved.optString("artist"))
                .setArtworkUri(resolved.optString("thumbnail").takeIf {
                    it.startsWith("https://") || it.startsWith("http://")
                }?.let(android.net.Uri::parse)).build()).build()
    }

    fun shouldRefresh(error: PlaybackException): Boolean {
        val response = generateSequence<Throwable>(error) { it.cause }.take(10)
            .filterIsInstance<HttpDataSource.InvalidResponseCodeException>().firstOrNull()
        if (response != null) return response.responseCode in setOf(404, 410, 416, 500, 502, 503, 504)
        return error.errorCode in setOf(
            PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_FAILED,
            PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_TIMEOUT,
            PlaybackException.ERROR_CODE_IO_UNSPECIFIED,
            PlaybackException.ERROR_CODE_IO_READ_POSITION_OUT_OF_RANGE,
            PlaybackException.ERROR_CODE_PARSING_MANIFEST_MALFORMED
        )
    }

    fun failureMessage(code: String): String = when (code) {
        NativePlaybackAccess.ERROR_CODE -> NativePlaybackAccess.MESSAGE
        "video_only" -> "Open this track in the video player."
        "access_denied", "authentication_required", "provider_verification_required", "drm_protected" ->
            "The provider doesn’t allow public playback of this track."
        "rate_limited" -> "The provider is busy. Try again later."
        "provider_timeout", "provider_temporary_failure", "provider_queue_timeout" ->
            "The stream timed out. Check your connection and retry."
        "compatible_stream_unavailable" -> "No playable audio was found for this track."
        else -> "Couldn’t load this track. Retry or choose another song."
    }
}
