package com.inzyhere.universalvideoextractor

import androidx.compose.runtime.staticCompositionLocalOf
import java.net.URI
import java.util.Locale
import androidx.lifecycle.ViewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** ViewModel-owned, account-scoped warm navigation state. Never persist playback grants or headers. */
internal class MobsterFeedNavigationCache(
    val disk: MobsterFeedCheckpointStore? = null,
    private val stillCurrent: () -> Boolean = { true },
    private val now: () -> Long = { android.os.SystemClock.elapsedRealtime() }
) {
    private fun report(surface: MobsterFeedMetrics.Surface, metric: MobsterFeedMetrics.Metric) {
        // Diagnostics must never prevent a cache read (including local JVM tests).
        runCatching { MobsterFeedMetrics.record(surface, metric, 1) }
    }
    private data class Entry(val value: Any, val writtenAt: Long)
    private val entries = mutableMapOf<String, Entry>()
    private val allowed = setOf("home", "live", "shorts", "music", "native-home", "music-external", "shorts-native-lanes")
    private val prepareLock=Mutex()
    @Volatile var prepared=false
        private set
    suspend fun prepare() = prepareLock.withLock {
        if(prepared || !stillCurrent()) return@withLock
        try { disk?.prepare() }
        catch(c:CancellationException) { throw c }
        catch(_:Exception) { /* Network remains available if disk fails. */ }
        if(stillCurrent()) prepared=true
    }

    fun <T : Any> read(key: String, type: Class<T>, maxAge: Long = 300_000L): T? {
        if(!stillCurrent()) return null
        val surface = MobsterFeedMetrics.surface(key)
        val entry = entries[key] ?: run {
            report(surface, MobsterFeedMetrics.Metric.NAV_CACHE_MISS)
            return null
        }
        val age = now() - entry.writtenAt
        if (age !in 0..maxAge || !type.isInstance(entry.value)) {
            entries.remove(key)
            report(surface, MobsterFeedMetrics.Metric.NAV_CACHE_MISS)
            return null
        }
        report(surface, MobsterFeedMetrics.Metric.NAV_CACHE_HIT)
        return type.cast(entry.value)
    }

    fun write(key: String, value: Any) {
        require(key in allowed)
        if(!stillCurrent()) return
        entries[key] = Entry(value, now())
    }

    fun clearMemory(key: String) { entries.remove(key) }
    fun clear(key: String) { clearMemory(key); if(stillCurrent()) disk?.clear(key) }
    fun clearAllMemory() { entries.clear() }
}

/** Single active viewer binding survives configuration changes, not account changes.
 * Process death is handled by the independent metadata database. */
internal class MobsterFeedNavigationViewModel:ViewModel() {
    data class Identity(val native:String?,val legacy:String?,val generation:Long)
    private var identity:Identity?=null
    private var cache:MobsterFeedNavigationCache?=null
    fun bind(value:Identity,create:()->MobsterFeedNavigationCache):MobsterFeedNavigationCache {
        if(identity==value) cache?.let { return it }
        cache?.clearAllMemory()
        identity=value
        return create().also { cache=it }
    }
    override fun onCleared() {
        cache?.clearAllMemory()
        cache=null; identity=null
    }
}

internal val LocalMobsterFeedNavigation = staticCompositionLocalOf<MobsterFeedNavigationCache?> { null }

internal object MobsterFeedRestore {
    const val MAX_ROWS = 200

    /** Only known public page routes; arbitrary direct media URLs are not reusable metadata. */
    fun publicPage(value: String): Boolean {
        if (value.length !in 1..2048 || value.any { it.isWhitespace() || it.isISOControl() || it == '\\' }) return false
        val uri = runCatching { URI(value) }.getOrNull() ?: return false
        val host = uri.host?.lowercase(Locale.ROOT)?.removePrefix("www.") ?: return false
        if (uri.scheme != "https" || uri.rawUserInfo != null || uri.port !in listOf(-1, 443) ||
            uri.rawFragment != null) return false
        val path = uri.path.orEmpty()
        val query = uri.rawQuery
        return when (host) {
            "youtube.com", "m.youtube.com" -> when {
                path == "/watch" -> query?.matches(Regex("v=[A-Za-z0-9_-]{11}")) == true
                else -> query == null && path.matches(Regex("/(shorts|live)/[A-Za-z0-9_-]{11}/?"))
            }
            "youtu.be" -> query == null && path.matches(Regex("/[A-Za-z0-9_-]{11}/?"))
            "vimeo.com" -> query == null && path.matches(Regex("/[0-9]+/?"))
            "dailymotion.com" -> query == null && path.matches(Regex("/video/[A-Za-z0-9]+/?"))
            "tiktok.com" -> query == null && path.matches(Regex("/@[A-Za-z0-9_.-]+/video/[0-9]+/?"))
            "instagram.com" -> query == null && path.matches(Regex("/(reel|p)/[A-Za-z0-9_-]+/?"))
            "twitch.tv", "kick.com" -> query == null && path.matches(Regex("/[A-Za-z0-9_]+/?"))
            else -> false
        }
    }

    fun publicArtwork(value: String): String {
        val uri = runCatching { URI(value) }.getOrNull() ?: return ""
        return value.takeIf {
            uri.scheme == "https" && uri.host in setOf("i.ytimg.com", "img.youtube.com") &&
                uri.rawUserInfo == null && uri.port in listOf(-1, 443) &&
                uri.rawQuery == null && uri.rawFragment == null && value.length <= 2048
        }.orEmpty()
    }

    /** Keep the visible item in a bounded window rather than dropping it for the newest tail. */
    fun <T> window(rows: List<T>, anchor: String?, limit: Int = MAX_ROWS, identity: (T) -> String): List<T> {
        require(limit > 0)
        val at = if (anchor == null) -1 else rows.indexOfFirst { identity(it) == anchor }
        val start = if (at < 0) (rows.size - limit).coerceAtLeast(0)
            else (at - limit / 4).coerceIn(0, (rows.size - limit).coerceAtLeast(0))
        return rows.drop(start).take(limit)
    }

    fun <T> index(rows: List<T>, anchor: String?, identity: (T) -> String): Int =
        if (anchor == null) 0 else rows.indexOfFirst { identity(it) == anchor }.coerceAtLeast(0)
}
