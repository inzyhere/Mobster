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
    /**
     * A domain transition may pause a long-form session without forgetting its
     * queue. Retain stable identities only, scoped to the same account/session.
     * A live broadcast or credential-bearing direct source is not resumable.
     */
    fun retainNativeForDomainSwitch() {
        val current = native ?: return
        if (!current.owner.matchesCurrent() || current.sessionGeneration != MobsterSession.sessionGeneration.value ||
            current.liveStreamId != null || current.liveProviderStreamId != null || current.surface == "live") {
            clearNative()
            return
        }
        fun safe(url: String) = VideoHandoffRetentionPolicy.stableIdentity(url,
            MobsterFeedRestore.publicPage(url), MobsterCommunityMedia.isReference(url))
        fun safeItem(item: PlayerQueueItem): PlayerQueueItem? = item.takeIf {
            safe(it.url) && (it.contentContext == null || it.contentContext.isValid())
        }?.copy(
            thumbnail = item.thumbnail.takeIf { it.startsWith("https://") && safe(it) }.orEmpty(),
            channelUrl = item.channelUrl.takeIf { it.startsWith("https://") && safe(it) }.orEmpty(),
            creatorAvatar = validatedPlaybackAvatar(item.creatorAvatar).takeIf { safe(it) }.orEmpty(),
            nativeDownloadAccount = null
        )
        val active = safeItem(current.item) ?: run { clearNative(); return }
        native = current.copy(item = active, queue = current.queue.mapNotNull(::safeItem))
    }

    fun clearNative() { native = null }

}
