package com.inzyhere.universalvideoextractor

import java.net.URLEncoder
import java.nio.charset.StandardCharsets

/** Explicit hand-off to the official music service. This is not a stream or download URL. */
internal object MusicSourceDiscovery {
    fun youtubeMusicSearchUrl(query: String): String? {
        val term = query.trim()
        if (term.length !in 2..100 || term.any { it.isISOControl() }) return null
        return "https://music.youtube.com/search?q=" +
            URLEncoder.encode(term, StandardCharsets.UTF_8.name())
    }

    /** Interleave source lanes for a compact discovery shelf, retaining their existing rank. */
    fun <T : Any> quickPicks(native: List<T>, external: List<T>, limit: Int, key: (T) -> String): List<T> {
        if (limit <= 0) return emptyList()
        val seen = HashSet<String>()
        val picks = ArrayList<T>()
        for (index in 0 until maxOf(native.size, external.size)) {
            for (item in listOfNotNull(native.getOrNull(index), external.getOrNull(index))) {
                if (seen.add(key(item))) picks.add(item)
                if (picks.size == limit) return picks
            }
        }
        return picks
    }
}
