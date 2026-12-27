package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class NativePlaybackAccessTest {
    @Test fun providerPagesAndUnverifiedTransportRequireAuthorization() {
        listOf(
            "https://www.youtube.com/watch?v=abcdefghijk",
            "https://youtu.be/abcdefghijk",
            "https://m.youtube.com/shorts/abcdefghijk",
            "https://music.youtube.com/watch?v=abcdefghijk",
            "https://www.youtube-nocookie.com/embed/abcdefghijk",
            "https://YOUTUBE.COM./live/abcdefghijk",
            "https://rr1.example.googlevideo.com/videoplayback?mime=audio%2Fmp4",
            "https://youtube.com/playlist?list=example"
        ).forEach { assertTrue(it, NativePlaybackAccess.requiresAuthorizedStream(it)) }
    }

    @Test fun localAndIndependentNativeSourcesAreNotProviderPages() {
        listOf(
            "content://media/external/audio/media/1",
            "file:///data/user/0/test.mp4",
            "https://mobster.online/video/example.mp4",
            "https://cdn.example.org/track.mp3",
            "https://cdn.example.org/video.m3u8",
            "https://archive.org/details/open_media",
            "https://example.org/path/youtube.com",
            "https://youtube.com.example.org/sample.mp4",
            "https://example.org/?url=https%3A%2F%2Fyoutube.com",
            "mobster://media/video/42"
        ).forEach { assertFalse(it, NativePlaybackAccess.requiresAuthorizedStream(it)) }
    }
    @Test fun discoveryLabelOnlyMarksKnownMetadataOnlySources() {
        assertEquals("Playback unavailable", NativePlaybackAccess.discoveryLabel("https://www.youtube.com/watch?v=test"))
        assertNull(NativePlaybackAccess.discoveryLabel("https://www.youtube.com/watch?v=abcdefghijk"))
        assertTrue(NativePlaybackAccess.requiresAuthorizedStream("https://www.youtube.com/watch?v=abcdefghijk"))
        assertEquals("Playback unavailable", NativePlaybackAccess.discoveryLabel("https://rr.example.googlevideo.com/video"))
        assertNull(NativePlaybackAccess.discoveryLabel("https://cdn.example.org/video.mp4"))
        assertNull(NativePlaybackAccess.discoveryLabel("content://media/external/video/media/42"))
        assertNull(NativePlaybackAccess.discoveryLabel("mobster://media/video/42"))
    }
}
