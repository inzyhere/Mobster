package com.inzyhere.universalvideoextractor

/** Application-looper ownership: exactly one controller for the visible player. */
internal class ShortsAdaptiveOwner<P : Any, C : Any>(
    private val releaseController: (C) -> Unit
) {
    private var owner: P? = null
    var controller: C? = null
        private set

    fun bind(player: P, create: () -> C): C {
        if (owner === player) controller?.let { return it }
        clear()
        val next = create()
        owner = player
        controller = next
        return next
    }

    fun clearIfOwnedBy(player: P) {
        if (owner === player) clear()
    }

    fun clear() {
        val previous = controller
        owner = null
        controller = null
        previous?.let(releaseController)
    }
}
