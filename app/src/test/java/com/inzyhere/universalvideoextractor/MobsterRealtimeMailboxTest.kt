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
        assertTrue(replay.switchSession("a",1L))
        replay.cursor="42"
        assertFalse(replay.switchSession("a",1L))
        assertEquals("42",replay.cursor)
        assertTrue(replay.switchSession("b",1L))
        assertNull(replay.cursor)
        replay.cursor="99"
        assertTrue(replay.switchSession(null,2L))
        assertNull(replay.cursor)
        assertTrue(replay.switchSession("b",1L))
        assertNull(replay.cursor)
    }
    @Test fun sameAccountReplacementCannotResumePreviousCredentials() {
        val replay=RealtimeAccountCursor()
        assertTrue(replay.switchSession("a",7L))
        replay.cursor="123"
        assertTrue(replay.matches("a",7L))
        assertFalse(replay.matches("a",8L))
        assertTrue(replay.switchSession("a",8L))
        assertNull(replay.cursor)
        assertFalse(replay.matches("a",7L))
        replay.cursor="124"
        assertFalse(replay.switchSession("a",8L))
        assertEquals("124",replay.cursor)
    }

    @Test fun viewOnlyMatchesExactAccountAndAuthenticationGeneration() {
        val view=MobsterRealtime.View(owner="a",sessionGeneration=7L)
        assertTrue(view.matches("a",7L))
        assertFalse(view.matches("a",8L))
        assertFalse(view.matches("b",7L))
        assertFalse(view.matches(null,7L))
    }

}
