package com.inzyhere.universalvideoextractor

/** Bounded, memory-only UI projections. Never store auth responses, grants, or media bytes. */
internal class MobsterSurfaceMemoryCache(
    private val now: () -> Long = { System.nanoTime() / 1_000_000L },
    private val capacity: Int = 8,
    private val freshMs: Long = 30_000L,
    private val retainMs: Long = 120_000L
) {
    data class Scope(val owner: String, val generation: Long)
    class Ticket internal constructor(val scope: Scope, val epoch: Long)
    data class Read(val payload: String, val fresh: Boolean, val revision: Long)
    private data class Entry(val payload: String, val revision: Long, val timestamp: Long)
    private val entries = LinkedHashMap<String, Entry>(16, .75f, true)
    private var scope: Scope? = null
    private var epoch = 0L

    init { require(capacity > 0 && freshMs in 1 until retainMs) }

    // The caller must verify the active account/generation before invoking any operation.
    private fun bind(value: Scope) {
        if (scope != value) { clear(); scope = value }
    }
    @Synchronized fun clear() { entries.clear(); scope = null; epoch++ }
    @Synchronized fun ticket(owner: Scope): Ticket { bind(owner); return Ticket(owner, epoch) }
    @Synchronized fun invalidate(owner: Scope, route: String) {
        bind(owner); entries.remove(route); epoch++
    }
    @Synchronized fun read(owner: Scope, route: String, revision: Long): Read? {
        bind(owner)
        val entry = entries[route] ?: return null
        val age = now() - entry.timestamp
        if (age < 0 || age >= retainMs) { entries.remove(route); return null }
        return Read(entry.payload, age < freshMs && entry.revision == revision, entry.revision)
    }
    @Synchronized fun put(ticket: Ticket, route: String, revision: Long, payload: String, refresh: Boolean): Boolean {
        if (ticket.scope != scope || ticket.epoch != epoch || payload.length > 256_000) return false
        val timestamp = if (refresh) now() else entries[route]?.timestamp ?: return false
        val savedRevision = if (refresh) revision else entries[route]?.revision ?: return false
        entries[route] = Entry(payload, savedRevision, timestamp)
        while (entries.size > capacity) entries.remove(entries.keys.first())
        return true
    }
}

internal object MobsterWarmSurfaceCache {
    val memory = MobsterSurfaceMemoryCache()
}
