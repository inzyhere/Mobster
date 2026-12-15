package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.channels.Channel

/** Non-blocking callback delivery. On overflow, close the mailbox so that
 * the consumer can never wait indefinitely for a dropped terminal signal. */
internal fun <T> offerRealtimeSignal(inbox: Channel<T>, event: T): Boolean {
    if (inbox.trySend(event).isSuccess) return true
    inbox.close()
    return false
}

/** One budget for opening and receiving the first accepted protocol frame. */
internal fun realtimeOpeningRemainingMs(deadline: Long, now: Long): Long =
    (deadline - now).coerceAtLeast(0L)

/** A cursor-only resume with no changes can legitimately receive no initial frame. */
internal fun realtimeNeedsInitialFrame(cursor: String?, hasScopes: Boolean): Boolean =
    cursor == null || hasScopes
