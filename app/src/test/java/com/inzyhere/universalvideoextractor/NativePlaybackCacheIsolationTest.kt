package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DataSpec
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@UnstableApi
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], manifest = Config.NONE)
class NativePlaybackCacheIsolationTest {
    private val id = "11111111-1111-4111-8111-111111111111"

    @Test fun nativeAudioIdentityDoesNotUsePublicCache() {
        assertTrue(MediaPlaybackCache.isAccountScoped("mobster-audio:$id"))
        assertFalse(MediaPlaybackCache.isAccountScoped("mobster-audio:invalid"))
        assertFalse(MediaPlaybackCache.isAccountScoped("https://example.com/video.mp4"))
        assertFalse(MediaPlaybackCache.isAccountScoped(""))
    }

    @Test fun nativeVideoIdentityDoesNotUsePublicCache() {
        if (BuildConfig.MOBSTER_ACCOUNT_API_URL.isBlank()) return
        assertTrue(MediaPlaybackCache.isAccountScoped(MobsterCommunityMedia.reference(id)))
        assertTrue(MediaPlaybackCache.isAccountScoped(MobsterCommunityMedia.reference(id, asset = true)))
        assertFalse(MediaPlaybackCache.isAccountScoped(MobsterCommunityMedia.reference(id) + "?extra=1"))
    }

    @Test fun uncachedTransportStillReadsInlineCaptions() {
        val app = RuntimeEnvironment.getApplication()
        val source = MediaPlaybackCache.accountScopedDataSourceFactory(app).createDataSource()
        val expected = "WEBVTT\n\n"
        val uri = Uri.parse("data:text/vtt;base64,V0VCVlRUCgo=")
        val buffer = ByteArray(expected.toByteArray().size)
        try {
            assertEquals(buffer.size.toLong(), source.open(DataSpec.Builder().setUri(uri).build()))
            var offset = 0
            while (offset < buffer.size) {
                val count = source.read(buffer, offset, buffer.size - offset)
                assertTrue(count > 0)
                offset += count
            }
            assertEquals(expected, buffer.toString(Charsets.UTF_8))
        } finally {
            source.close()
        }
    }

    @Test fun staleSessionTransportRejectsOpenBeforeUpstreamRead() {
        val app = RuntimeEnvironment.getApplication()
        val source = MediaPlaybackCache.accountScopedDataSourceFactory(app,
            sessionGeneration = MobsterSession.sessionGeneration.value - 1).createDataSource()
        try {
            val error = runCatching {
                source.open(DataSpec.Builder().setUri(Uri.parse("data:text/plain;base64,SGVsbG8=")).build())
            }.exceptionOrNull()
            assertTrue(error is java.io.IOException)
            assertEquals("Playback account changed", error?.message)
        } finally {
            source.close()
        }
    }

}
