package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import android.os.SystemClock
import android.util.Log
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.security.MessageDigest
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.LinkedHashMap

/**
 * Short-lived cache for resolved playback URLs.
 *
 * Extractor calls are expensive and signed CDN URLs are temporary. Keep a small
 * in-memory cache so Home prewarming, Shorts paging and the full player can share
 * a recent resolution without persisting source cookies or signed URLs to disk.
 * Concurrent requests for the same page+headers are coalesced into one extraction.
 */
internal object PlaybackStreamResolver {
    private data class Entry(val payload: String, val expiresAtMs: Long)

    private const val DEFAULT_TTL_MS = 45_000L
    private const val MAX_ENTRIES = 24
    private const val MAX_LOCKS = 64
    private const val SIGNED_URL_SAFETY_MS = 5_000L
    private val lock = Any()
    private val entries = object : LinkedHashMap<String, Entry>(MAX_ENTRIES, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, Entry>?): Boolean =
            size > MAX_ENTRIES
    }
    private val keyLocks = object : LinkedHashMap<String, Mutex>(MAX_LOCKS, 0.75f, true) {}

    private fun keyFor(pageUrl: String, headersJson: String): String {
        val digest = MessageDigest.getInstance("SHA-256")
            .digest((pageUrl + "\u0000" + headersJson).toByteArray(Charsets.UTF_8))
        return digest.joinToString("") { "%02x".format(it) }
    }

    private fun mutexFor(key: String): Mutex = synchronized(lock) {
        keyLocks[key] ?: Mutex().also { mutex ->
            keyLocks[key] = mutex
            if (keyLocks.size > MAX_LOCKS) {
                val iterator = keyLocks.entries.iterator()
                while (keyLocks.size > MAX_LOCKS && iterator.hasNext()) {
                    val entry = iterator.next()
                    if (entry.key != key && !entry.value.isLocked) iterator.remove()
                }
            }
        }
    }

    private fun cacheTtlMs(payload: JSONObject, nowEpochMs: Long): Long {
        val urls = listOf(
            payload.optString("url"),
            payload.optString("video_url"),
            payload.optString("audio_url")
        ).filter { it.startsWith("https://") || it.startsWith("http://") }
        val expiries = urls.mapNotNull { raw ->
            runCatching {
                val uri = Uri.parse(raw)
                val queryNames = uri.queryParameterNames.associateBy { it.lowercase() }
                fun parameter(name: String) = queryNames[name.lowercase()]?.let(uri::getQueryParameter)
                val absolute = listOf("expire", "expires", "exp")
                    .firstNotNullOfOrNull { parameter(it)?.toLongOrNull() }
                if (absolute != null) {
                    // Providers use either epoch seconds or epoch milliseconds.
                    if (absolute > 10_000_000_000L) absolute / 1_000L else absolute
                } else {
                    val signedAt = parameter("x-amz-date") ?: parameter("x-goog-date")
                    val lifetimeSeconds = parameter("x-amz-expires")?.toLongOrNull()
                        ?: parameter("x-goog-expires")?.toLongOrNull()
                    if (signedAt != null && lifetimeSeconds != null) {
                        val formatter = DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmmss'Z'")
                        val signedInstant = formatter.parse(signedAt).let {
                            java.time.LocalDateTime.from(it).toInstant(ZoneOffset.UTC)
                        }
                        signedInstant.epochSecond + lifetimeSeconds
                    } else null
                }
            }.getOrNull()
        }
        if (expiries.isEmpty()) return DEFAULT_TTL_MS
        val remaining = expiries.minOrNull()!! * 1_000L - nowEpochMs - SIGNED_URL_SAFETY_MS
        return minOf(DEFAULT_TTL_MS, remaining).coerceAtLeast(0L)
    }

    suspend fun resolve(
        context: Context,
        pageUrl: String,
        headersJson: String,
        forceRefresh: Boolean = false
    ): String = withContext(Dispatchers.IO) {
        val key = keyFor(pageUrl, headersJson)
        val keyMutex = mutexFor(key)
        val wasInFlight = keyMutex.isLocked
        keyMutex.withLock {
            val now = SystemClock.elapsedRealtime()
            synchronized(lock) {
                if (forceRefresh) {
                    entries.remove(key)
                } else {
                    entries[key]?.takeIf { it.expiresAtMs > now }?.let {
                        Log.d("MobsterPlaybackMetrics", "resolver_cache_hit")
                        if (wasInFlight) Log.d("MobsterPlaybackMetrics", "resolver_inflight_deduplicated")
                        return@withLock it.payload
                    }
                    entries.remove(key)
                }
            }

            val startedAt = SystemClock.elapsedRealtime()
            ensureVidzapPython(context.applicationContext)
            val payload = Python.getInstance().getModule("feed_bridge").callAttr(
                "resolve_playback_url",
                pageUrl,
                context.applicationInfo.nativeLibraryDir + "/libqjs.so",
                headersJson
            ).toString()

            val json = runCatching { JSONObject(payload) }.getOrNull()
            val hasPlayableUrl = json?.let { parsed ->
                parsed.optBoolean("ok") && (
                    parsed.optString("url").startsWith("https://") ||
                        parsed.optString("url").startsWith("http://") ||
                        ((parsed.optString("video_url").startsWith("https://") ||
                            parsed.optString("video_url").startsWith("http://")) &&
                            (parsed.optString("audio_url").startsWith("https://") ||
                                parsed.optString("audio_url").startsWith("http://")))
                    )
            } == true
            var ttlMs = 0L
            if (hasPlayableUrl && json != null) {
                ttlMs = cacheTtlMs(json, System.currentTimeMillis())
                if (ttlMs > 0L) {
                    synchronized(lock) {
                        entries[key] = Entry(payload, SystemClock.elapsedRealtime() + ttlMs)
                    }
                }
            }
            val mode = json?.optString("mode").orEmpty()
            Log.d(
                "MobsterPlaybackMetrics",
                "resolver_ms=${SystemClock.elapsedRealtime() - startedAt} success=$hasPlayableUrl " +
                    "mode=$mode cache_ttl_ms=$ttlMs inflight_deduplicated=$wasInFlight"
            )
            payload
        }
    }

    fun invalidate(pageUrl: String, headersJson: String) {
        val key = keyFor(pageUrl, headersJson)
        synchronized(lock) { entries.remove(key) }
    }
}
