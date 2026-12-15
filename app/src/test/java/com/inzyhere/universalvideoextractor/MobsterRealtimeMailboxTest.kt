package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test

class MobsterRealtimeMailboxTest {
    @Test fun normalDeliveryPreservesOrder() = runBlocking {
        val inbox = Channel<Int>(2)
        assertTrue(offerRealtimeSignal(inbox, 1))
        assertTrue(offerRealtimeSignal(inbox, 2))
        assertEquals(1, inbox.receive())
        assertEquals(2, inbox.receive())
        assertTrue(offerRealtimeSignal(inbox, 3))
        assertEquals(3, inbox.receive())
        inbox.cancel()
    }

    @Test fun overflowClosesAfterBoundedBufferIsDrained() = runBlocking {
        val inbox = Channel<Int>(2)
        assertTrue(offerRealtimeSignal(inbox, 1))
        assertTrue(offerRealtimeSignal(inbox, 2))
        assertFalse(offerRealtimeSignal(inbox, 3))
        assertEquals(1, inbox.receive())
        assertEquals(2, inbox.receive())
        assertTrue(inbox.receiveCatching().isClosed)
        assertFalse(offerRealtimeSignal(inbox, 4))
    }

    @Test fun cancelledMailboxRejectsLateCallbacks() {
        val inbox = Channel<String>(1)
        inbox.cancel()
        assertFalse(offerRealtimeSignal(inbox, "late"))
        assertTrue(inbox.tryReceive().isClosed)
    }

    @Test fun openingDeadlineDoesNotRestartOnSocketOpen() {
        assertEquals(25_000L, realtimeOpeningRemainingMs(26_000L, 1_000L))
        assertEquals(5_000L, realtimeOpeningRemainingMs(26_000L, 21_000L))
        assertEquals(0L, realtimeOpeningRemainingMs(26_000L, 26_000L))
        assertEquals(0L, realtimeOpeningRemainingMs(26_000L, 30_000L))
    }
    @Test fun initialFrameOnlyRequiredForResetOrScope() {
        assertTrue(realtimeNeedsInitialFrame(null, false))
        assertTrue(realtimeNeedsInitialFrame(null, true))
        assertTrue(realtimeNeedsInitialFrame("0", true))
        assertFalse(realtimeNeedsInitialFrame("0", false))
    }
    @Test fun replayCursorSurvivesSameAccountButNotAccountChanges() {
        val replay=RealtimeAccountCursor()
        assertTrue(replay.switchAccount("a"))
        replay.cursor="42"
        assertFalse(replay.switchAccount("a"))
        assertEquals("42",replay.cursor)
        assertTrue(replay.switchAccount("b"))
        assertNull(replay.cursor)
        replay.cursor="99"
        assertTrue(replay.switchAccount(null))
        assertNull(replay.cursor)
        assertTrue(replay.switchAccount("b"))
        assertNull(replay.cursor)
    }
}
