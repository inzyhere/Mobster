package com.inzyhere.universalvideoextractor

import android.content.Intent
import android.net.Uri
import androidx.media3.common.C
import androidx.media3.common.util.UnstableApi
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.SQLiteMode

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], manifest = Config.NONE)
// These tests inspect Media3 session ownership/control state, not SQLite internals.
// Use Robolectric's supported legacy SQLite shadow to avoid the host-native
// SQLiteConnectionNatives JNI mismatch in headless JVM runs.
@SQLiteMode(SQLiteMode.Mode.LEGACY)
@UnstableApi
class VideoSessionTest {
    @Test fun preloadedTransportRequiresMatchingAudioHeadersAndFreshness() {
        fun fingerprint(audio: String, token: String): String? =
            mobsterTransportFingerprint(org.json.JSONObject()
                .put("video_url", "https://example.org/video")
                .put("audio_url", audio)
                .put("audio_headers", org.json.JSONObject().put("Referer", token)))
        val original = fingerprint("https://example.org/audio", "a")
        assertNotNull(original)
        assertTrue(mobsterCanReusePreload(original, original, 100L, 99L, false))
        assertFalse(mobsterCanReusePreload(original, original, 100L, 100L, false))
        assertFalse(mobsterCanReusePreload(original, original, 100L, 99L, true))
        assertFalse(mobsterCanReusePreload(original, fingerprint("https://example.org/new-audio", "a"), 100L, 99L, false))
        assertFalse(mobsterCanReusePreload(original, fingerprint("https://example.org/audio", "b"), 100L, 99L, false))
        assertFalse(mobsterCanReusePreload(null, null, 100L, 99L, false))
    }

    @Test fun rebindKeepsThePausedSessionAndTrackPreferences() {
        val controller = Robolectric.buildService(MobsterPlaybackService::class.java).create()
        try {
            fun bind() = controller.get().onBind(Intent(MobsterPlaybackService.ACTION_LOCAL_BIND))
                as MobsterPlaybackService.LocalBinder
            val original = bind()
            val uri = Uri.parse("content://media/external/video/media/42")
            original.playLocalMedia(uri, "Local", uri.toString())
            val player = original.player
            player.pause()
            player.seekTo(1234)
            player.setPlaybackSpeed(1.5f)
            player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                .setMaxVideoSize(1280, 720).setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true).build()
            val returned = bind()
            assertSame(player, returned.player)
            assertTrue(returned.canAttachVideo(uri.toString(), null))
            assertFalse(returned.canAttachVideo("another", null))
            assertEquals(1234L, returned.player.currentPosition)
            assertFalse(returned.player.playWhenReady)
            assertEquals(1.5f, returned.player.playbackParameters.speed)
            assertEquals(720, returned.player.trackSelectionParameters.maxVideoHeight)
            assertTrue(C.TRACK_TYPE_TEXT in returned.player.trackSelectionParameters.disabledTrackTypes)
            MobsterPlaybackService.pauseForBackground()
            MobsterPlaybackService.restoreVideoSession()
            assertSame(player, bind().player)
            assertFalse(player.playWhenReady)
            assertEquals(1234L, player.currentPosition)
            returned.playLocalMedia(Uri.parse("content://media/external/audio/media/43"), "Song", "song", true)
            assertTrue(MobsterPlaybackService.musicSessionActive.value)
            assertFalse(returned.canAttachVideo(uri.toString(), null))
            returned.playLocalMedia(uri, "Local", uri.toString())
            assertFalse(MobsterPlaybackService.musicSessionActive.value)
            assertSame(player, returned.player)
            val lease = Any()
            assertTrue(returned.beginRestrictedMedia(lease))
            assertSame(lease, returned.restrictedMediaOwner.value)
            assertFalse(returned.canAttachVideo(uri.toString(), null))
            assertEquals(0, returned.player.mediaItemCount)
            returned.endRestrictedMedia(Any())
            assertSame(lease, returned.restrictedMediaOwner.value)
            returned.endRestrictedMedia(lease)
            assertNull(returned.restrictedMediaOwner.value)
        } finally {
            controller.destroy()
        }
    }

    @Test fun explicitShortsPlaySuspendsManagedMusicWithoutDiscardingQueueOrPosition() {
        val controller = Robolectric.buildService(MobsterPlaybackService::class.java).create()
        try {
            val binder = controller.get().onBind(Intent(MobsterPlaybackService.ACTION_LOCAL_BIND))
                as MobsterPlaybackService.LocalBinder
            val uri = Uri.parse("content://media/external/audio/media/91")
            val track = PlayerQueueItem(uri.toString(), "Current track")
            val next = PlayerQueueItem("content://media/external/audio/media/92", "Next track")
            binder.playLocalMedia(uri, track.title, "local-media:" + uri.toString().hashCode(), audioOnly = true)
            binder.startAudio(track, listOf(next), uri, attach = true)
            val player = binder.player
            player.seekTo(4321L)
            val timeline = requireNotNull(binder.audioState.value).timeline

            MobsterPlaybackService.yieldMusicToShorts()

            assertTrue(MobsterPlaybackService.musicSessionActive.value)
            assertTrue(MobsterPlaybackService.musicSuspendedForShorts.value)
            assertFalse(player.playWhenReady)
            assertFalse(requireNotNull(binder.audioState.value).playRequested)
            assertEquals(timeline, binder.audioState.value?.timeline)
            assertSame(player, binder.player)
            assertEquals(4321L, player.currentPosition)

            binder.resumeAudio()
            assertFalse(MobsterPlaybackService.musicSuspendedForShorts.value)
            assertTrue(requireNotNull(binder.audioState.value).playRequested)
            assertEquals(timeline, binder.audioState.value?.timeline)
            assertTrue(player.playWhenReady)
        } finally {
            controller.destroy()
        }
        assertFalse(MobsterPlaybackService.musicSuspendedForShorts.value)
    }

    @Test fun longVideoDismissRestoresPausedManagedMusicQueueWithoutItsOldTransport() {
        val controller = Robolectric.buildService(MobsterPlaybackService::class.java).create()
        try {
            val binder = controller.get().onBind(Intent(MobsterPlaybackService.ACTION_LOCAL_BIND))
                as MobsterPlaybackService.LocalBinder
            val uri = Uri.parse("content://media/external/audio/media/101")
            val track = PlayerQueueItem(uri.toString(), "Current track")
            val next = PlayerQueueItem("content://media/external/audio/media/102", "Next track")
            binder.playLocalMedia(uri, track.title, "local-media:" + uri.toString().hashCode(), audioOnly = true)
            binder.startAudio(track, listOf(next), uri, attach = true)
            val player = binder.player
            player.seekTo(7654L)
            val timeline = requireNotNull(binder.audioState.value).timeline
            val video = Uri.parse("content://media/external/video/media/103")

            MobsterPlaybackService.selectExplicitVideo(video.toString())
            binder.playLocalMedia(video, "Video", video.toString())
            assertNull(binder.audioState.value)
            assertFalse(MobsterPlaybackService.musicSessionActive.value)
            assertSame(player, binder.player)

            binder.stopPlayback(preserveMusic = true, restoreSuspendedMusic = true)
            val recovered = requireNotNull(binder.audioState.value)
            assertEquals(timeline, recovered.timeline)
            assertEquals(7654L, recovered.recoveryPositionMs)
            assertFalse(recovered.playRequested)
            assertFalse(player.playWhenReady)
            assertEquals(0, player.mediaItemCount)
            assertTrue(MobsterPlaybackService.musicSessionActive.value)

            binder.stopPlayback()
            assertNull(binder.audioState.value)
            assertFalse(MobsterPlaybackService.musicSessionActive.value)
        } finally {
            controller.destroy()
        }
    }

    @Test fun socialPagesRequireResolutionAndManifestsStayNative() {
        for (host in listOf("www.facebook.com", "www.instagram.com", "vimeo.com")) {
            assertTrue(MobsterPlaybackRouter.route("https://$host/watch/42") is
                MobsterPlaybackRouter.Route.ResolveProvider)
        }
        val hls = MobsterPlaybackRouter.route("https://cdn.example.org/live.m3u8?sig=42")
        val dash = MobsterPlaybackRouter.route("https://cdn.example.org/live.mpd")
        assertEquals(MobsterPlaybackRouter.Delivery.HLS, (hls as MobsterPlaybackRouter.Route.NativeMedia).delivery)
        assertEquals(MobsterPlaybackRouter.Delivery.DASH, (dash as MobsterPlaybackRouter.Route.NativeMedia).delivery)
    }

    @Test fun surfaceHandoffPreservesPlayerAndRejectsStaleLowerPriorityUpdates() {
        val controller = Robolectric.buildService(MobsterPlaybackService::class.java).create()
        val views = mutableListOf<androidx.media3.ui.PlayerView>()
        try {
            val binder = controller.get().onBind(Intent(MobsterPlaybackService.ACTION_LOCAL_BIND))
                as MobsterPlaybackService.LocalBinder
            val player = binder.player
            fun view() = androidx.media3.ui.PlayerView(controller.get()).also { views.add(it) }
            val inline = view()
            val watch = view()
            val mini = view()
            val restricted = view()
            MobsterVideoSurface.attach(inline, player, MobsterVideoSurface.Role.INLINE)
            assertSame(player, inline.player)
            MobsterVideoSurface.attach(watch, player, MobsterVideoSurface.Role.WATCH)
            assertNull(inline.player)
            assertSame(player, watch.player)
            MobsterVideoSurface.attach(inline, player, MobsterVideoSurface.Role.INLINE)
            MobsterVideoSurface.attach(mini, player, MobsterVideoSurface.Role.MINI)
            MobsterVideoSurface.detach(inline)
            assertNull(mini.player)
            assertSame(player, watch.player)
            MobsterVideoSurface.attach(restricted, player, MobsterVideoSurface.Role.RESTRICTED)
            assertNull(watch.player)
            MobsterVideoSurface.attach(watch, player, MobsterVideoSurface.Role.WATCH)
            assertSame(player, restricted.player)
            MobsterVideoSurface.detach(restricted)
            MobsterVideoSurface.attach(mini, player, MobsterVideoSurface.Role.MINI)
            assertSame(player, mini.player)
            assertSame(player, binder.player)
        } finally {
            views.forEach { MobsterVideoSurface.detach(it) }
            controller.destroy()
        }
    }

    @Test fun explicitSelectionPreservesSameSessionAndStopsUnrelatedMedia() {
        val controller = Robolectric.buildService(MobsterPlaybackService::class.java).create()
        try {
            val binder = controller.get().onBind(Intent(MobsterPlaybackService.ACTION_LOCAL_BIND))
                as MobsterPlaybackService.LocalBinder
            val uri = Uri.parse("content://media/external/video/media/71")
            val key = uri.toString()
            binder.playLocalMedia(uri, "First", key)
            val player = binder.player
            player.pause()
            player.seekTo(2345L)
            MobsterPlaybackService.selectExplicitVideo(key)
            assertSame(player, binder.player)
            assertEquals(2345L, player.currentPosition)
            assertFalse(player.playWhenReady)
            MobsterPlaybackService.toggleVideo(key)
            assertTrue(player.playWhenReady)
            MobsterPlaybackService.toggleVideo(key)
            assertFalse(player.playWhenReady)
            MobsterPlaybackService.selectExplicitVideo("content://media/external/video/media/72")
            assertEquals(0, player.mediaItemCount)
            assertFalse(binder.canAttachVideo(key, null))
        } finally {
            controller.destroy()
        }
    }

    @Test fun explicitRefreshReplacesPreparedSourceEvenWhenPrimaryUriIsUnchanged() {
        val controller = Robolectric.buildService(MobsterPlaybackService::class.java).create()
        try {
            val binder = controller.get().onBind(Intent(MobsterPlaybackService.ACTION_LOCAL_BIND))
                as MobsterPlaybackService.LocalBinder
            val player = binder.player
            val key = "https://example.org/watch/refresh"
            val uri = Uri.parse("content://media/external/video/media/73")
            val factory = androidx.media3.exoplayer.source.ProgressiveMediaSource.Factory(
                androidx.media3.datasource.DefaultDataSource.Factory(controller.get()))
            fun item(title: String) = androidx.media3.common.MediaItem.Builder()
                .setMediaId(key).setUri(uri)
                .setMediaMetadata(androidx.media3.common.MediaMetadata.Builder().setTitle(title).build())
                .build()
            val first = item("Original")
            binder.play(factory.createMediaSource(first), key, mediaItem = first)
            player.pause()
            val refreshed = item("Refreshed")
            binder.play(factory.createMediaSource(refreshed), key, mediaItem = refreshed)
            assertEquals("Original", player.currentMediaItem?.mediaMetadata?.title?.toString())
            assertFalse(player.playWhenReady)
            binder.play(factory.createMediaSource(refreshed), key, mediaItem = refreshed,
                forceSourceReplacement = true, startPositionMs = 3210L, startPlaying = false)
            assertSame(player, binder.player)
            assertEquals("Refreshed", player.currentMediaItem?.mediaMetadata?.title?.toString())
            assertEquals(3210L, player.currentPosition)
            assertFalse(player.playWhenReady)
        } finally {
            controller.destroy()
        }
    }

    @Test fun compactWatchHostPassesOutsideDownEventsToUnderlyingFeed() {
        val context = org.robolectric.RuntimeEnvironment.getApplication()
        val host = MobsterWatchHostLayout(context)
        host.layout(0, 0, 400, 400)
        host.isClickable = true
        host.setOnTouchListener { _, _ -> true }
        host.interactiveBounds = androidx.compose.ui.geometry.Rect(200f, 200f, 400f, 400f)
        fun touch(action: Int, x: Float, y: Float): Boolean {
            val event = android.view.MotionEvent.obtain(0L, 10L, action, x, y, 0)
            return try { host.dispatchTouchEvent(event) } finally { event.recycle() }
        }
        assertFalse(touch(android.view.MotionEvent.ACTION_DOWN, 40f, 40f))
        assertTrue(touch(android.view.MotionEvent.ACTION_DOWN, 300f, 300f))
        // A drag that started inside the player remains owned even if the finger leaves it.
        assertTrue(touch(android.view.MotionEvent.ACTION_MOVE, 40f, 40f))
        assertTrue(touch(android.view.MotionEvent.ACTION_UP, 40f, 40f))
    }
}
