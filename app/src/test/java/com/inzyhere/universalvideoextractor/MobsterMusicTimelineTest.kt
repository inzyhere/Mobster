package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterMusicTimelineTest {
    @Test fun duplicateOccurrencesHaveIndependentIdentityAndCanBeSelected() {
        val first = MusicTimeline.start("A", listOf("B", "A", "C"))
        assertEquals(4, (listOf(first.current) + first.upcoming).map { it.id }.distinct().size)
        val selected = first.select(first.upcoming[1].id)
        assertEquals("A", selected.current.track)
        assertNotEquals(first.current.id, selected.current.id)
        assertEquals(listOf("A", "B"), selected.past.map { it.track })
        assertEquals(listOf("C"), selected.upcoming.map { it.track })
        assertEquals("B", selected.previous().current.track)
    }

    @Test fun shuffleChangesActualNextOrderAndUnshuffleRestoresRemainingOrder() {
        val first = MusicTimeline.start("A", listOf("B", "C", "D"))
        val shuffled = first.toggleShuffle { it.reversed() }
        assertEquals(listOf("D", "C", "B"), shuffled.upcoming.map { it.track })
        assertEquals("D", shuffled.next().current.track)
        val restored = shuffled.next().toggleShuffle()
        assertFalse(restored.shuffle)
        assertEquals(listOf("B", "C"), restored.upcoming.map { it.track })
        assertEquals(shuffled.sessionId, restored.sessionId)
    }

    @Test fun reorderRemoveUndoAndExplicitEnqueueKeepOccurrenceIdentity() {
        val first = MusicTimeline.start("A", listOf("B", "C", "B"))
        val id = first.upcoming.last().id
        val reordered = first.move(id, 0)
        assertEquals(id, reordered.upcoming.first().id)
        val (removed, ticket) = reordered.remove(id)
        assertNotNull(ticket)
        assertEquals(reordered, removed.undo(requireNotNull(ticket)))
        val appended = removed.enqueue("E", false).enqueue("D", true)
        assertEquals(listOf("D", "B", "C", "E"), appended.upcoming.map { it.track })
        assertEquals("D", appended.next().current.track)
        assertNotEquals(first.sessionId, MusicTimeline.start("A", listOf("B")).sessionId)
    }

    @Test fun repeatAllWrapsButRepeatOffDoesNot() {
        val first = MusicTimeline.start("A", listOf("B", "C"))
        val end = first.next().next()
        assertEquals("C", end.current.track)
        assertEquals(end, end.next())
        val cycle = end.cycleRepeat().cycleRepeat().next()
        assertEquals("A", cycle.current.track)
        assertEquals(listOf("B", "C"), cycle.upcoming.map { it.track })
        assertTrue(cycle.past.isEmpty())
        assertEquals(0, cycle.cycleRepeat().repeatMode)
    }

    @Test fun selectingPastOccurrenceRestoresTheOriginalTimelineSuffix() {
        val first = MusicTimeline.start("A", listOf("B", "C", "A"))
        val third = first.next().next()
        val recalled = third.selectPast(first.current.id)
        assertEquals(first.current, recalled.current)
        assertEquals(listOf("B", "C", "A"), recalled.upcoming.map { it.track })
        assertTrue(recalled.past.isEmpty())
        assertEquals(first.sessionId, recalled.sessionId)
    }

    @Test fun invalidOrStaleActionsAreNoOpsAndBoundedQueueRemainsIntact() {
        val first = MusicTimeline.start("A", (0..120).map { it.toString() })
        assertEquals(100, first.upcoming.size)
        assertEquals(first, first.select("unknown"))
        assertEquals(first, first.move(first.upcoming.first().id, -1))
        assertEquals(first, first.enqueue("overflow", false))
        assertEquals(first, first.previous())
        assertNull(first.remove("unknown").second)
    }
}
