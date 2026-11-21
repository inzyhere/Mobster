package com.inzyhere.universalvideoextractor

import android.content.Context
import android.os.SystemClock
import android.util.Log
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.security.MessageDigest

/**
 * Short-lived cache for resolved playback URLs.
 *
 * Extractor calls are expensive and signed CDN URLs are temporary. Keep a small
 * in-memory cache so Home prewarming, Shorts paging and the full player can share
 * a recent resolution without persisting source cookies or signed URLs to disk.
 */
internal object PlaybackStreamResolver {
    private data class Entry(val payload: String, val expiresAtMs: Long)

    private const val TTL_MS = 45_000L
    private const val MAX_ENTRIES = 24
    private val lock = Any()
    private val entries = object : LinkedHashMap<String, Entry>(MAX_ENTRIES, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, Entry>?): Boolean =
            size > MAX_ENTRIES
    }

    private fun keyFor(pageUrl: String, headersJson: String): String {
        val digest = MessageDigest.getInstance("SHA-256")
            .digest((pageUrl + "\u0000" + headersJson).toByteArray(Charsets.UTF_8))
        return digest.joinToString("") { "%02x".format(it) }
    }

    suspend fun resolve(
        context: Context,
        pageUrl: String,
        headersJson: String,
        forceRefresh: Boolean = false
    ): String = withContext(Dispatchers.IO) {
        val key = keyFor(pageUrl, headersJson)
        val now = SystemClock.elapsedRealtime()
        synchronized(lock) {
            if (forceRefresh) {
                entries.remove(key)
            } else {
                entries[key]?.takeIf { it.expiresAtMs > now }?.let {
                    Log.d("MobsterPlaybackMetrics", "resolver_cache_hit")
                    return@withContext it.payload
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
                    (parsed.optString("video_url").startsWith("https://") &&
                        parsed.optString("audio_url").startsWith("https://"))
                )
        } == true
        if (hasPlayableUrl) {
            synchronized(lock) {
                entries[key] = Entry(payload, SystemClock.elapsedRealtime() + TTL_MS)
            }
        }
        Log.d(
            "MobsterPlaybackMetrics",
            "resolver_ms=${SystemClock.elapsedRealtime() - startedAt} success=$hasPlayableUrl"
        )
        payload
    }

    fun invalidate(pageUrl: String, headersJson: String) {
        val key = keyFor(pageUrl, headersJson)
        synchronized(lock) { entries.remove(key) }
    }
}
