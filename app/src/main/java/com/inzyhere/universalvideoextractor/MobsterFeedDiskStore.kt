package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.SharedPreferences
import androidx.compose.runtime.*
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.delay
import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest

internal interface MobsterFeedCheckpointStore {
    val maxRows: Int
    suspend fun prepare()
    fun read(surface: String): MobsterFeedDiskStore.Snapshot?
    fun write(surface: String, snapshot: MobsterFeedDiskStore.Snapshot)
    fun clear(surface: String)
}

/** Legacy bounded snapshots. Used only as migration source or fallback. */
internal class MobsterFeedDiskStore(
    context: Context, nativeOwner: String?, legacyOwner: String?,
    private val stillCurrent: () -> Boolean
) : MobsterFeedCheckpointStore {
    override val maxRows = MAX_ROWS
    override suspend fun prepare() = Unit
    private val prefs = context.applicationContext.getSharedPreferences("mobster_feed_restore_v1", Context.MODE_PRIVATE)
    private val owner = scope(nativeOwner, legacyOwner)

    init {
        synchronized(lock) {
            if (stillCurrent() && prefs.getString("owner", null) != owner)
                prefs.edit().clear().putString("owner", owner).apply()
        }
    }

    data class Row(val key: String, val title: String, val creator: String, val platform: String,
                   val artwork: String = "", val duration: Int = 0, val width: Int = 0, val height: Int = 0)
    data class Snapshot(val rows: List<Row>, val anchor: String?, val offset: Int, val page: Int,
                        val isStale: Boolean = false, val writtenAt: Long = 0L)

    override fun read(surface: String): Snapshot? = synchronized(lock) {
        if (!validScope(surface)) return@synchronized null
        val raw = prefs.getString(surface, null) ?: run {
            report(surface, MobsterFeedMetrics.Metric.DISK_CACHE_MISS)
            return@synchronized null
        }
        val result = runCatching {
            require(raw.length <= MAX_CHARS)
            val json = JSONObject(raw)
            require(json.getInt("version") == 1)
            val age = MobsterFeedCacheAge.state(System.currentTimeMillis(), json.getLong("writtenAt"), surface)
            require(age != MobsterFeedCacheAge.State.EXPIRED)
            val array = json.getJSONArray("rows")
            require(array.length() in 1..MAX_ROWS)
            val rows = (0 until array.length()).mapNotNull { i ->
                val row = array.getJSONObject(i)
                sanitize(surface, Row(row.getString("key"), row.optString("title"), row.optString("creator"),
                    row.optString("platform"), row.optString("artwork"), row.optInt("duration"),
                    row.optInt("width"), row.optInt("height")))
            }.distinctBy { it.key }
            require(rows.isNotEmpty())
            val anchor = json.optString("anchor").takeIf { value -> rows.any { it.key == value } }
            Snapshot(rows, anchor, if (anchor == null) 0 else json.optInt("offset").coerceIn(0, 100_000),
                json.optInt("page").coerceIn(0, MAX_PAGE), age == MobsterFeedCacheAge.State.STALE, json.getLong("writtenAt"))
        }.getOrNull()
        if (result == null) {
            prefs.edit().remove(surface).apply()
            report(surface, MobsterFeedMetrics.Metric.DISK_CACHE_MISS)
        } else {
            report(surface, MobsterFeedMetrics.Metric.DISK_CACHE_HIT)
            if (result.isStale) report(surface, MobsterFeedMetrics.Metric.STALE_SERVED)
        }
        result
    }

    override fun write(surface: String, snapshot: Snapshot) = synchronized(lock) {
        if (!validScope(surface)) return@synchronized
        val safe = snapshot.rows.mapNotNull { sanitize(surface, it) }.distinctBy { it.key }
        val rows = window(safe, snapshot.anchor)
        if (rows.isEmpty()) return@synchronized
        val anchor = snapshot.anchor?.takeIf { key -> rows.any { it.key == key } }
        val json = JSONObject().put("version", 1).put("page", snapshot.page.coerceIn(0, MAX_PAGE))
            .put("anchor", anchor.orEmpty()).put("offset", if (anchor == null) 0 else snapshot.offset.coerceIn(0, 100_000))
            .put("rows", JSONArray().apply { rows.forEach { row ->
                put(JSONObject().put("key", row.key).put("title", row.title).put("creator", row.creator)
                    .put("platform", row.platform).put("artwork", row.artwork).put("duration", row.duration)
                    .put("width", row.width).put("height", row.height))
            } })
        val previous = runCatching { JSONObject(prefs.getString(surface, "{}").orEmpty()) }.getOrNull()
        val oldTime = previous?.optLong("writtenAt", 0L) ?: 0L
        previous?.remove("writtenAt")
        val now = System.currentTimeMillis()
        if (previous?.toString() == json.toString()) return@synchronized
        // Saving a scroll anchor alone does not make older content fresh. A
        // checkpoint of stale restored rows must not extend their lifetime.
        val sameRows = previous?.optJSONArray("rows")?.toString() == json.getJSONArray("rows").toString()
        val writtenAt = when {
            (sameRows || snapshot.isStale) && oldTime in 1..now -> oldTime
            snapshot.isStale -> return@synchronized
            else -> now
        }
        val raw = json.put("writtenAt", writtenAt).toString()
        if (raw.length <= MAX_CHARS) prefs.edit().putString(surface, raw).apply()
    }

    private fun report(surface: String, metric: MobsterFeedMetrics.Metric) {
        runCatching { MobsterFeedMetrics.record(MobsterFeedMetrics.surface(surface), metric, 1) }
    }

    override fun clear(surface: String) = synchronized(lock) {
        if (validScope(surface)) prefs.edit().remove(surface).apply()
    }

    private fun validScope(surface: String) = surface in SURFACES && stillCurrent() && prefs.getString("owner", null) == owner

    companion object {
        private val lock = Any()
        private val SURFACES = setOf("home", "live", "shorts", "music")
        const val MAX_ROWS = 64
        const val MAX_PAGE = 1_000_000
        private const val MAX_CHARS = 240_000

        internal fun scope(native: String?, legacy: String?): String {
            val framed = listOf(native, legacy).joinToString("|") { if (it == null) "-" else "${it.length}:$it" }
            return MessageDigest.getInstance("SHA-256").digest(framed.toByteArray(Charsets.UTF_8))
                .joinToString("") { "%02x".format(it) }
        }

        internal fun fresh(now: Long, writtenAt: Long, surface: String): Boolean =
            MobsterFeedCacheAge.state(now, writtenAt, surface) == MobsterFeedCacheAge.State.FRESH

        internal fun sanitize(surface: String, row: Row): Row? {
            val allowed = if (surface == "music") MobsterMusicFeedApi.contentId(row.key)?.let {
                "mobster-audio:$it" == row.key
            } == true else MobsterFeedRestore.publicPage(row.key)
            if (!allowed) return null
            return row.copy(title = row.title.take(300), creator = row.creator.take(160),
                platform = if (surface == "music") "Mobster" else row.platform.take(80),
                artwork = if (surface == "music") "" else MobsterFeedRestore.publicArtwork(row.artwork),
                duration = row.duration.coerceIn(0, 86400),
                width = row.width.takeIf { it in 1..16384 } ?: 0,
                height = row.height.takeIf { it in 1..16384 } ?: 0)
        }

        internal fun window(rows: List<Row>, anchor: String?): List<Row> {
            val at = rows.indexOfFirst { it.key == anchor }.coerceAtLeast(0)
            val start = (at - 16).coerceIn(0, (rows.size - MAX_ROWS).coerceAtLeast(0))
            return rows.drop(start).take(MAX_ROWS)
        }
    }
}

/** Periodic checkpoints also run at ON_STOP and composition removal. No background service. */
@Composable
internal fun MobsterFeedCheckpoint(generation: Any?, enabled: Boolean, save: () -> Unit) {
    val latestSave by rememberUpdatedState(save)
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(generation, enabled, lifecycle) {
        if (!enabled) return@LaunchedEffect
        while (true) {
            if (lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) latestSave()
            delay(5_000L)
        }
    }
    DisposableEffect(generation, enabled, lifecycle) {
        val observer = LifecycleEventObserver { _, event ->
            if (enabled && event == Lifecycle.Event.ON_STOP) latestSave()
        }
        lifecycle.addObserver(observer)
        onDispose {
            lifecycle.removeObserver(observer)
            if (enabled) latestSave()
        }
    }
}
