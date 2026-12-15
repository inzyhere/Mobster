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
    val subtitles: List<MediaItem.SubtitleConfiguration>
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
        val uri = if (separate) video else stream
        val item = MediaItem.Builder().setMediaId(page).setUri(uri)
            .setMimeType(MobsterInstantPlaybackEngine.inferMimeType(uri, mime))
            .setMediaMetadata(MediaMetadata.Builder().setTitle(title).setDisplayTitle(title)
                .setArtworkUri(artwork.takeIf { it.startsWith("https://") || it.startsWith("http://") }
                    ?.let(Uri::parse)).build())
            .setSubtitleConfigurations(subtitles).build()
        val primary = MediaPlaybackCache.mediaSourceFactory(context.applicationContext,
            if (separate) videoHeaders else headers).createMediaSource(item)
        val media = if (separate) {
            val sound = MediaPlaybackCache.mediaSourceFactory(context.applicationContext, audioHeaders)
                .createMediaSource(MediaItem.fromUri(audio))
            MergingMediaSource(true, primary, sound)
        } else primary
        play(media, page, descriptor(), item, forceSourceReplacement,
            startPositionMs, startPlaying, resumeSavedPosition)
    }
}
