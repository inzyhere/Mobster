package com.inzyhere.universalvideoextractor


/** In-process, short-lived handoff. Never put a provider playback grant in an exported intent. */
internal object MobsterVideoHandoff {
    data class Native(val item: PlayerQueueItem, val surface: String,
                      val queue: List<PlayerQueueItem>, val owner: MobsterFeedOwner,
                      val sessionGeneration: Long,
                      val liveStreamId: String? = null, val liveProvider: String? = null,
                      val liveProviderStreamId: String? = null,
                      val offlinePlaylistId: String? = null, val offlinePlaylistPosition: Int? = null)
    // Metadata only; the service remains the authority on the live media and playhead.
    private var native: Native? = null
    fun rememberNative(item: PlayerQueueItem, surface: String, queue: List<PlayerQueueItem>,
                       liveStreamId: String? = null, liveProvider: String? = null,
                       liveProviderStreamId: String? = null,
                       offlinePlaylistId: String? = null, offlinePlaylistPosition: Int? = null) {
        native = Native(item, surface, queue.take(20), MobsterFeedOwner.capture(),
            MobsterSession.sessionGeneration.value,
            liveStreamId, liveProvider, liveProviderStreamId, offlinePlaylistId, offlinePlaylistPosition)
    }
    fun nativeFor(url: String): Native? {
        val current = native ?: return null
        if (!current.owner.matchesCurrent() ||
            current.sessionGeneration != MobsterSession.sessionGeneration.value) {
            native = null
            return null
        }
        return current.takeIf { it.item.url == url }
    }
    fun clearNative() { native = null }

}
