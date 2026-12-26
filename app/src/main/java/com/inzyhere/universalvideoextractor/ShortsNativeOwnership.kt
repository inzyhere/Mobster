package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/**
 * Main-thread lease for native Shorts playback across simultaneously composed
 * routes. Revocation is synchronous, separate from Compose's visual state.
 * A stale route can release only its own lease.
 */
internal class ShortsNativeOwnership {
    private data class Lease(val owner: Any, val pause: () -> Unit)
    private var current: Lease? = null

    fun claim(owner: Any, pause: () -> Unit) {
        val previous = current
        if (previous?.owner === owner) return
        current = Lease(owner, pause)
        previous?.pause?.invoke()
    }

    fun release(owner: Any) {
        if (current?.owner === owner) current = null
    }

    fun revoke() {
        val previous = current
        current = null
        previous?.pause?.invoke()
    }
}

internal val shortsNativeOwnership = ShortsNativeOwnership()

/** One foreground route may request playback, including provider surfaces. */
internal class ShortsForegroundOwnership(private val native: ShortsNativeOwnership) {
    private val selected = MutableStateFlow<Any?>(null)
    val owner: StateFlow<Any?> = selected

    fun enter(route: Any) {
        if (selected.value === route) return
        selected.value = null
        native.revoke()
        selected.value = route
    }

    fun leave(route: Any) {
        if (selected.value !== route) return
        selected.value = null
        native.revoke()
    }

    fun owns(route: Any): Boolean = selected.value === route
}

internal val shortsForegroundOwnership = ShortsForegroundOwnership(shortsNativeOwnership)
