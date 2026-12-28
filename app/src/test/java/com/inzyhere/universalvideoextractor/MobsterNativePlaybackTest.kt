package com.inzyhere.universalvideoextractor

import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.hls.HlsMediaSource
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], manifest = Config.NONE)
class MobsterNativePlaybackTest {
    @Test fun youtubePagesResolveNativelyAndShareTheirVideoIdentity() {
        val id = "abcdefghijk"
        for (url in listOf(
            "https://www.youtube.com/watch?v=$id",
            "https://m.youtube.com/shorts/$id?feature=share",
            "https://youtu.be/$id",
            "https://youtube.com/live/$id",
            "https://www.youtube-nocookie.com/embed/$id"
        )) {
            assertEquals(id, MobsterPlaybackRouter.youtubeVideoId(url))
            assertEquals(MobsterPlaybackRouter.Route.ResolveProvider("youtube"), MobsterPlaybackRouter.route(url))
        }
        assertNull(MobsterPlaybackRouter.youtubeVideoId("https://youtube.com.example/watch?v=$id"))
        assertEquals(MobsterPlaybackRouter.Route.Invalid, MobsterPlaybackRouter.route("https://user@youtube.com/watch?v=$id"))
    }

    @Test fun publicDomainCopyUsesPublisherPageWithExactIdentity() {
        val id = "abcdefghijk"
        val youtube = "https://www.youtube.com/watch?v=$id"
        val commons = "https://commons.wikimedia.org/wiki/File%3ASilent_clip.webm"
        val payload = JSONObject().put("ok", true).put("resolution_path", "commons_verified_youtube_mirror")
            .put("original_source_url", youtube).put("mime_type", "video/webm")
            .put("license", "public domain").put("source_url", commons)
        assertEquals(commons, MobsterPublicDomainMirror.verifiedPage(payload, id))
        assertEquals(MobsterPlaybackRouter.Route.ResolveProvider("wikimedia-commons"), MobsterPlaybackRouter.route(commons))
        val uri = android.net.Uri.parse(commons)
        assertFalse(MobsterExtractionEngine.DirectMediaAdapter().canHandle(uri))
        assertFalse(MobsterExtractionEngine.PublicPageMetadataAdapter().canHandle(uri))
        assertNull(MobsterPublicDomainMirror.exactId("https://www.youtube.com/watch?v=$id&v=12345678901"))
        assertNull(MobsterPublicDomainMirror.exactId("https://youtube.com.example/watch?v=$id"))
        assertNull(MobsterPublicDomainMirror.verifiedPage(JSONObject(payload.toString()).put("license", "CC BY"), id))
        assertNull(MobsterPublicDomainMirror.verifiedPage(JSONObject(payload.toString()).put("source_url", "https://googlevideo.com/test.mp4"), id))
        assertNull(MobsterPublicDomainMirror.verifiedPage(JSONObject(payload.toString()).put("original_source_url", "https://youtu.be/12345678901"), id))
        val request = android.content.Intent(VideoRequest.ACTION).putExtra(VideoRequest.EXTRA_PLAYER_URL, youtube)
            .putExtra(VideoRequest.EXTRA_PLAYER_HEADERS, "old-origin-headers").putExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_ID, "old-channel")
        assertTrue(MobsterPublicDomainMirror.eligible(request))
        val revised = MobsterPublicDomainMirror.rewrite(request, commons)
        assertEquals(commons, revised.getStringExtra(VideoRequest.EXTRA_PLAYER_URL))
        assertFalse(revised.hasExtra(VideoRequest.EXTRA_PLAYER_HEADERS))
        assertFalse(revised.hasExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_ID))
        assertFalse(MobsterPublicDomainMirror.eligible(android.content.Intent(request).putExtra(VideoRequest.EXTRA_PLAYER_SURFACE, "music")))
    }

    @Test fun publicPosterCandidatesKeepProviderArtworkAndUseCanonicalFallback() {
        val page = "https://youtu.be/abcdefghijk"
        val canonical = "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg"
        val provided = "https://cdn.example.org/poster.jpg"
        assertEquals(listOf(provided, canonical),
            MobsterPlaybackRouter.publicPosterCandidates(page, provided))
        assertEquals(listOf(canonical),
            MobsterPlaybackRouter.publicPosterCandidates(page, canonical))
        assertEquals(listOf(canonical),
            MobsterPlaybackRouter.publicPosterCandidates(page, ""))
        assertEquals(listOf(canonical),
            MobsterPlaybackRouter.publicPosterCandidates(page,
                "https://i.ytimg.com/vi/12345678901/hqdefault.jpg"))
        assertEquals(emptyList<String>(),
            MobsterPlaybackRouter.publicPosterCandidates("https://user@youtu.be/abcdefghijk", ""))
        assertEquals(listOf(canonical),
            MobsterPlaybackRouter.publicPosterCandidates(page, "http://cdn.example.org/poster.jpg"))
        assertEquals(listOf(provided),
            MobsterPlaybackRouter.publicPosterCandidates("https://example.org/video", "//cdn.example.org/poster.jpg"))
        assertEquals(emptyList<String>(),
            MobsterPlaybackRouter.publicPosterCandidates("https://youtube.com.example/watch?v=abcdefghijk",
                "https://user:secret@cdn.example.org/poster.jpg"))
    }

    @Test fun extensionlessPlaylistBuildsAnHlsSourceUsingStableTrackIdentity() {
        val key = "https://soundcloud.com/artist/track"
        val url = "https://cdn.example.org/playlist/signed?expires=123"
        val payload = JSONObject().put("mode", "audio").put("url", url)
            .put("mime_type", "application/x-mpegURL")
        MobsterAudioStream.normalize(payload)
        val item = MobsterAudioStream.mediaItem(payload, key)
        assertEquals(key, item.mediaId)
        assertEquals(url, item.localConfiguration?.uri.toString())
        assertEquals(MimeTypes.APPLICATION_M3U8, item.localConfiguration?.mimeType)
        val factory = DefaultMediaSourceFactory(DefaultHttpDataSource.Factory())
        assertTrue(factory.createMediaSource(item) is HlsMediaSource)
    }

    @Test fun progressiveAudioAndVideoOnlyResultsStayDistinct() {
        val url = "https://cdn.example.org/audio.mp3"
        val payload = JSONObject().put("url", url).put("mime_type", "audio/mpeg")
        MobsterAudioStream.normalize(payload)
        val item = MobsterAudioStream.mediaItem(payload, "song")
        assertEquals(MimeTypes.AUDIO_MPEG, item.localConfiguration?.mimeType)
        val factory = DefaultMediaSourceFactory(DefaultHttpDataSource.Factory())
        assertTrue(factory.createMediaSource(item) is ProgressiveMediaSource)
        val combined = JSONObject().put("mode", "combined").put("url", "https://cdn.example.org/movie.mp4")
        MobsterAudioStream.normalize(combined)
        assertFalse(combined.has("audio_url"))
    }

    @Test fun refreshIsLimitedToRecoverablePlaybackErrors() {
        fun refresh(code: Int) = MobsterAudioStream.shouldRefresh(PlaybackException("error", null, code))
        assertTrue(refresh(PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_TIMEOUT))
        assertFalse(refresh(PlaybackException.ERROR_CODE_DRM_LICENSE_EXPIRED))
        assertFalse(refresh(PlaybackException.ERROR_CODE_IO_BAD_HTTP_STATUS))
        assertFalse(refresh(PlaybackException.ERROR_CODE_DECODING_FORMAT_UNSUPPORTED))
    }
}
