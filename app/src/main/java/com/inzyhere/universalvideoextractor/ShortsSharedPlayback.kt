package com.inzyhere.universalvideoextractor

import android.content.Context
import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.media3.common.MediaItem
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.MediaSource

/** Application-owned native Shorts engine with generation-scoped route leases. */
@androidx.annotation.OptIn(UnstableApi::class)
private object SharedShortsPlayback {
    data class AccountKey(val owner: MobsterFeedOwner?, val generation: Long)

    private val idleHandler = Handler(Looper.getMainLooper())
    private var pool: SharedShortsLeasePool<AccountKey, ShortsPlaybackEngine>? = null
    private val disposeIdle = Runnable { pool?.disposeIdle() }

    fun accountKey(): AccountKey = AccountKey(
        runCatching { MobsterFeedOwner.capture() }.getOrNull(),
        MobsterSession.sessionGeneration.value
    )

    fun acquire(context: Context, route: Any): SharedShortsLeasePool.Lease<AccountKey, ShortsPlaybackEngine> {
        idleHandler.removeCallbacks(disposeIdle)
        val app = context.applicationContext
        val current = pool ?: SharedShortsLeasePool<AccountKey, ShortsPlaybackEngine>(
            create = { ShortsPlaybackEngine(app) },
            reset = { it.resetForRoute() },
            dispose = { it.release() }
        ).also { pool = it }
        return current.acquire(accountKey(), route)
    }

    fun enter(lease: SharedShortsLeasePool.Lease<AccountKey, ShortsPlaybackEngine>) {
        if (lease.key == accountKey()) pool?.enter(lease)
    }

    fun owns(lease: SharedShortsLeasePool.Lease<AccountKey, ShortsPlaybackEngine>, epoch: Long? = null): Boolean =
        lease.key == accountKey() && pool?.owns(lease, epoch) == true

    fun epoch(lease: SharedShortsLeasePool.Lease<AccountKey, ShortsPlaybackEngine>): Long? =
        if (lease.key == accountKey()) pool?.epoch(lease) else null

    fun leave(lease: SharedShortsLeasePool.Lease<AccountKey, ShortsPlaybackEngine>) {
        pool?.leave(lease)
    }

    fun release(lease: SharedShortsLeasePool.Lease<AccountKey, ShortsPlaybackEngine>) {
        if (pool?.release(lease) == true) {
            // Only an idle resource retention budget, never a playback/UI delay.
            // resetForRoute already dropped every route-specific source immediately.
            idleHandler.removeCallbacks(disposeIdle)
            idleHandler.postDelayed(disposeIdle, 20_000L)
        }
    }
}

/** A route-scoped capability, not a player owner. Stale callbacks cannot alter
 * another route's shared engine, queue, renderer or preloaded URLs. */
@androidx.annotation.OptIn(UnstableApi::class)
internal class ShortsPlaybackCoordinator(context: Context, private val route: Any) {
    private val app = context.applicationContext
    private var lease by mutableStateOf(SharedShortsPlayback.acquire(app, route))
    private var released = false

    private val engine get() = lease.engine
    private fun owns(): Boolean = !released && shortsForegroundOwnership.owns(route) &&
        SharedShortsPlayback.owns(lease)

    val routeEpoch: Long? get() = if (owns()) SharedShortsPlayback.epoch(lease) else null
    fun ownsEpoch(epoch: Long?): Boolean = epoch != null && owns() && SharedShortsPlayback.owns(lease, epoch)
    val activeMediaId: String? get() = if (owns()) engine.activeMediaId else null
    val activeQuality: Int get() = if (owns()) engine.activeQuality else 0
    val player: ExoPlayer get() = engine.player

    fun enter() {
        if (released) return
        if (lease.key != SharedShortsPlayback.accountKey()) {
            SharedShortsPlayback.release(lease)
            lease = SharedShortsPlayback.acquire(app, route)
        }
        SharedShortsPlayback.enter(lease)
    }

    fun leave() = SharedShortsPlayback.leave(lease)

    fun register(mediaItem: MediaItem, mediaSource: MediaSource, index: Int,
                 standbyFactory: (() -> MediaSource)?, sessionGeneration: Long?, epoch: Long?): Boolean {
        if (!ownsEpoch(epoch)) return false
        engine.register(mediaItem, mediaSource, index, standbyFactory, sessionGeneration)
        return engine.hasSource(mediaItem.mediaId)
    }

    fun switchNativeQuality(mediaId: String, index: Int, raw: String,
                            recovery: Boolean = false, epoch: Long?): Boolean =
        ownsEpoch(epoch) && engine.switchNativeQuality(mediaId, index, raw, recovery)

    fun activate(mediaId: String, index: Int, playWhenReady: Boolean, muted: Boolean,
                 epoch: Long?): Boolean =
        ownsEpoch(epoch) && engine.activate(mediaId, index, playWhenReady, muted)

    fun awaitingSource(index: Int) { if (owns()) engine.awaitingSource(index) }
    fun hasSource(mediaId: String): Boolean = owns() && engine.hasSource(mediaId)
    fun evictInactiveSources() { if (owns()) engine.evictInactiveSources() }
    fun deactivate(mediaId: String, retainStandby: Boolean = false) {
        if (owns()) engine.deactivate(mediaId, retainStandby)
    }
    fun pause() { if (owns()) engine.pause() }
    fun resetFeed() { if (owns()) engine.resetFeed() }

    fun release() {
        if (released) return
        released = true
        SharedShortsPlayback.release(lease)
    }
}
