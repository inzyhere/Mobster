package com.inzyhere.universalvideoextractor

import android.os.SystemClock
import android.util.Log
import java.util.ArrayDeque
import kotlin.math.ceil

/** Local bounded diagnostics. Fixed metric names only; no user or content identifiers. */
internal object MobsterFeedMetrics {
    enum class Surface { HOME, LIVE, SHORTS, MUSIC, SHARED }
    enum class Metric { FIRST_PAGE_MS, APPEND_PAGE_MS, PAGE_ROWS, PAGE_ERROR, PAGE_CANCELLED,
        NAV_CACHE_HIT, NAV_CACHE_MISS, DISK_CACHE_HIT, DISK_CACHE_MISS, STALE_SERVED, AUDIO_START_MS, VIDEO_FIRST_FRAME_MS, REBUFFER_MS,
        PLAYBACK_ERROR, DROPPED_FRAMES, MEDIA_CACHE_BYTES, UPSTREAM_BYTES, JAVA_HEAP_USED_BYTES }

    private data class Key(val surface: Surface, val metric: Metric)
    private val windows = mutableMapOf<Key, MetricWindow>()
    fun now(): Long = SystemClock.elapsedRealtime()

    fun elapsed(surface: Surface, metric: Metric, started: Long) {
        record(surface, metric, (now() - started).coerceAtLeast(0))
    }

    @Synchronized
    fun record(surface: Surface, metric: Metric, value: Long) {
        val window = windows.getOrPut(Key(surface, metric)) { MetricWindow() }
        val summary = window.add(value.coerceAtLeast(0))
        if (summary.count == 1L || summary.count % 16L == 0L) {
            Log.i("MobsterFeedMetrics",
                "surface=${surface.name.lowercase()} metric=${metric.name.lowercase()} count=${summary.count} " +
                    "sum=${summary.sum} window=${summary.windowSize} p50=${summary.p50} p95=${summary.p95}")
        }
    }

    fun page(surface: Surface, append: Boolean, started: Long, rows: Int) {
        elapsed(surface, if (append) Metric.APPEND_PAGE_MS else Metric.FIRST_PAGE_MS, started)
        record(surface, Metric.PAGE_ROWS, rows.toLong())
    }

    fun heap(surface: Surface) {
        val runtime = Runtime.getRuntime()
        record(surface, Metric.JAVA_HEAP_USED_BYTES, runtime.totalMemory() - runtime.freeMemory())
    }

    fun surface(name: String): Surface = when (name) {
        "home" -> Surface.HOME
        "live" -> Surface.LIVE
        "shorts", "shorts-native-lanes" -> Surface.SHORTS
        "music", "music-external" -> Surface.MUSIC
        else -> Surface.SHARED
    }
}

/** Rolling percentiles, cumulative count and saturating sum. */
internal class MetricWindow {
    data class Summary(val count: Long, val sum: Long, val windowSize: Int, val p50: Long, val p95: Long)
    private val samples = ArrayDeque<Long>()
    private var count = 0L
    private var sum = 0L

    fun add(raw: Long): Summary {
        val value = raw.coerceAtLeast(0)
        count = if (count == Long.MAX_VALUE) count else count + 1
        sum = if (value > Long.MAX_VALUE - sum) Long.MAX_VALUE else sum + value
        samples.addLast(value)
        if (samples.size > 128) samples.removeFirst()
        val sorted = samples.sorted()
        fun percentile(fraction: Double) = sorted[(ceil(sorted.size * fraction).toInt() - 1).coerceIn(0, sorted.lastIndex)]
        return Summary(count, sum, sorted.size, percentile(.5), percentile(.95))
    }
}
