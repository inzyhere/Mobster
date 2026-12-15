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

/** In-process replay state survives temporary loss of all foreground leases.
 * Never resume another account's cursor, including after a sign-out. */
internal class RealtimeAccountCursor {
    private var owner: String? = null
    var cursor: String? = null

    fun switchAccount(account: String?): Boolean {
        if (owner == account) return false
        owner = account
        cursor = null
        return true
    }
}
