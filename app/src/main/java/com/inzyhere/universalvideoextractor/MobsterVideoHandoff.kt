package com.inzyhere.universalvideoextractor


/** In-process, short-lived handoff. Never put a provider playback grant in an exported intent. */
internal object MobsterVideoHandoff {
    data class Native(val item: PlayerQueueItem, val surface: String,
                      val queue: List<PlayerQueueItem>, val owner: MobsterFeedOwner)
    // Metadata only; the service remains the authority on the live media and playhead.
    private var native: Native? = null
    fun rememberNative(item: PlayerQueueItem, surface: String, queue: List<PlayerQueueItem>) {
        native = Native(item, surface, queue.take(20), MobsterFeedOwner.capture())
    }
    fun nativeFor(url: String): Native? {
        val current = native ?: return null
        if (!current.owner.matchesCurrent() || current.item.url != url) {
            native = null
            return null
        }
        return current
    }
    fun clearNative() { native = null }

}
