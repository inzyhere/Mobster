package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MobsterMusicSocialIdentityTest {
    private val api = "https://api.example.org"
    private val id = "12345678-1234-1234-1234-123456789abc"

    @Test fun nativeCatalogueAudioSharesTheExistingAssetDiscussion() {
        assertEquals("$api/v1/community/assets/$id", musicSocialReference("mobster-audio:$id", false, api))
        assertNull(musicSocialReference("mobster-audio:invalid", false, api))
        assertNull(musicSocialReference("mobster-audio:$id", true, api))
        val asset = "$api/v1/community/assets/$id"
        val post = "$api/v1/community/media/$id"
        assertEquals(asset, musicSocialReference(asset, false, api))
        assertEquals(post, musicSocialReference(post, false, api))
        assertNull(musicSocialReference(post + "?token=private", false, api))
    }

    @Test fun externalAudioUsesStablePublicIdentityOnly() {
        for (url in listOf("https://music.youtube.com/watch?v=abcdefghijk",
            "https://youtu.be/abcdefghijk", "https://archive.org/details/public-audio",
            "https://video.example.org/videos/watch/$id",
            "https://soundcloud.com/example-artist/example-track",
            "https://example.bandcamp.com/track/example-track",
            "https://commons.wikimedia.org/wiki/File:Example_Audio.ogg")) {
            assertEquals(url, musicSocialReference(url, false, api))
        }
    }

    @Test fun commonsOriginalAudioMapsToMetadataWithoutSendingDeliveryUrl() {
        assertEquals("https://commons.wikimedia.org/wiki/File:Example_Audio.ogg",
            musicSocialReference("https://upload.wikimedia.org/wikipedia/commons/a/ab/Example_Audio.ogg", false, api))
        assertNull(musicSocialReference("https://upload.wikimedia.org/wikipedia/commons/a/ab/Example_Audio.ogg?token=private", false, api))
    }

    @Test fun localFilesAndSignedMediaNeverLeaveDevice() {
        for (url in listOf("content://media/external/audio/1", "file:///private/song.mp3",
            "https://cdn.example.org/song.mp3", "https://youtu.be/abcdefghijk?token=private",
            "https://music.youtube.com/watch?v=abcdefghijk&signature=secret",
            "https://user:pass@archive.org/details/song", "https://archive.org:444/details/song",
            "https://archive.org/details/song#private", "https://127.0.0.1/videos/watch/$id",
            "https://soundcloud.com/example/sets", "https://example.bandcamp.com/album/example",
            "https://commons.wikimedia.org/wiki/File:example.jpg")) {
            assertNull(url, musicSocialReference(url, false, api))
        }
    }
}
