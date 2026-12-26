package com.inzyhere.universalvideoextractor

/**
 * Main-thread pool: one resource for an account/generation key. Route handles
 * are identity-based and a stale handle cannot reset or release a new owner.
 * The host may dispose an idle pool after a resource-only timeout.
 */
internal class SharedShortsLeasePool<K : Any, E : Any>(
    private val create: (K) -> E,
    private val reset: (E) -> Unit,
    private val dispose: (E) -> Unit
) {
    class Lease<K : Any, E : Any> internal constructor(
        internal val key: K,
        val engine: E,
        internal val route: Any
    )

    private var key: K? = null
    private var engine: E? = null
    private val clients = java.util.IdentityHashMap<Lease<K, E>, Unit>()
    private var active: Lease<K, E>? = null
    private var generation = 0L

    private fun nextEpoch() {
        generation = if (generation == Long.MAX_VALUE) 1L else generation + 1L
    }

    fun acquire(key: K, route: Any): Lease<K, E> {
        if (this.key != key) {
            disposeCurrent()
            this.key = key
        }
        val current = engine ?: create(key).also { engine = it }
        return Lease(key, current, route).also { clients[it] = Unit }
    }

    fun enter(lease: Lease<K, E>): Boolean {
        if (!clients.containsKey(lease) || engine !== lease.engine) return false
        if (active === lease) return true
        val old = active
        active = null
        nextEpoch()
        // Old asynchronous UI callbacks cannot mutate the engine during reset.
        if (old != null) reset(lease.engine)
        active = lease
        return true
    }

    fun epoch(lease: Lease<K, E>): Long? = generation.takeIf { owns(lease) }

    fun owns(lease: Lease<K, E>, expectedEpoch: Long? = null): Boolean =
        active === lease && engine === lease.engine &&
            (expectedEpoch == null || expectedEpoch == generation)

    fun leave(lease: Lease<K, E>) {
        if (!owns(lease)) return
        active = null
        nextEpoch()
        reset(lease.engine)
    }

    /** True means no live handles remain and idle cleanup may be scheduled. */
    fun release(lease: Lease<K, E>): Boolean {
        leave(lease)
        clients.remove(lease)
        return clients.isEmpty()
    }

    fun disposeIdle() {
        if (clients.isEmpty()) disposeCurrent()
    }

    private fun disposeCurrent() {
        active = null
        nextEpoch()
        clients.clear()
        val previous = engine
        engine = null
        key = null
        if (previous != null) dispose(previous)
    }
}
