package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.concurrent.atomic.AtomicLong

/** Explicitly audited metadata reads, not grants, feeds, security or mutations. */
internal fun parallelAccountRead(method: String, path: String): Boolean =
    method == "GET" && path in setOf(
        "/me/profile", "/me/notifications?summary=1",
        "/me/recommendations/hidden-creators"
    )

/** Session and credential changes use the session mutex. The mutation counter
 * also accepts transfer completion outside that mutex. */
internal class AccountReadFence {
    data class Stamp(val session: Long, val mutation: Long, val credential: Long)
    private val session = MutableStateFlow(0L)
    val sessionGeneration = session.asStateFlow()
    private val mutation = AtomicLong()
    private var credential = 0L
    fun stamp() = Stamp(session.value, mutation.get(), credential)
    fun sessionChanged() { session.value++; mutation.incrementAndGet(); credential++ }
    fun mutationStarted() { mutation.incrementAndGet() }
    fun credentialChanged() { credential++ }
    fun sameSession(stamp: Stamp) = stamp.session == session.value
    fun sameData(stamp: Stamp) = sameSession(stamp) && stamp.mutation == mutation.get()
}

/** Share only currently running identical reads. No response TTL or disk cache.
 * A canceled follower never cancels its leader; a canceled leader releases followers.
 * Only immutable JSON text is shared, so each caller parses its own object. */
internal class AccountReadFlights(private val capacity: Int = 32) {
    data class Key(val stamp: AccountReadFence.Stamp, val path: String)
    private val active = HashMap<Key, CompletableDeferred<Result<String>?>>()
    private val monitor = Any()

    init { require(capacity > 0) }

    suspend fun execute(key: Key, fetch: suspend () -> String): String {
        repeat(2) {
            val (flight, leader) = synchronized(monitor) {
                val existing = active[key]
                if (existing != null) existing to false
                else if (active.size >= capacity) null to false
                else {
                    val created = CompletableDeferred<Result<String>?>()
                    active[key] = created
                    created to true
                }
            }
            if (flight == null) return fetch()
            if (!leader) {
                val result = flight.await()
                if (result != null) return result.getOrThrow()
                return@repeat
            }
            var result: Result<String>? = null
            try {
                val value = fetch()
                currentCoroutineContext().ensureActive()
                result = Result.success(value)
                return value
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failure: Throwable) {
                result = Result.failure(failure)
                throw failure
            } finally {
                synchronized(monitor) {
                    if (active[key] === flight) active.remove(key)
                }
                flight.complete(result)
            }
        }
        return fetch()
    }
}
