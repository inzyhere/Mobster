package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class MobsterMusicCheckpointTest {
    @Test fun restoresOccurrenceOrderOnlyForOriginalOwner() {
        val track = PlayerQueueItem("content://media/external/audio/media/1", "Local fixture")
        val other = PlayerQueueItem("content://media/external/audio/media/2", "Another fixture")
        val original = MusicTimeline.start(track, listOf(other, track))
            .toggleShuffle { it.reversed() }.cycleRepeat().next()
        val raw = requireNotNull(MobsterMusicCheckpoint.encode(original, "owner"))
        val restored = requireNotNull(MobsterMusicCheckpoint.decode(raw, "owner"))
        assertEquals(original, restored)
        assertNull(MobsterMusicCheckpoint.decode(raw, "other"))
        assertNull(MobsterMusicCheckpoint.decode(raw, null))
    }
    @Test fun audioHandoffPreservesDuplicateOccurrencesAndRejectsOfficialVideoSource() {
        val a = PlayerQueueItem("https://example.invalid/music/a", "First")
        val b = PlayerQueueItem("https://example.invalid/music/b", "Second")
        val official = PlayerQueueItem("https://www.youtube.com/watch?v=12345678901", "Official")
        val decoded = parseMusicSourceQueue(encodeMusicSourceQueue(listOf(a, b, a, official)))
        assertEquals(listOf(a, b, a), decoded)
    }
    @Test fun refusesTransportCredentialsAndOfficialVideoAudioQueue() {
        val signed = PlayerQueueItem("https://example.invalid/audio?token=secret", "Signed fixture")
        val official = PlayerQueueItem("https://www.youtube.com/watch?v=12345678901", "Official fixture")
        assertNull(MobsterMusicCheckpoint.encode(MusicTimeline.start(signed, emptyList()), null))
        assertNull(MobsterMusicCheckpoint.encode(MusicTimeline.start(official, emptyList()), null))
        assertNull(MobsterMusicCheckpoint.decode("broken", null))
    }
}
