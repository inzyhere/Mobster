package com.inzyhere.universalvideoextractor

/** Bound retained MediaSources, independently of feed row retention.
 * Input is in insertion order. The attached source is never an eviction candidate.
 */
internal fun <K> playbackSourceEvictions(
    ranks: Map<K, Int>, active: K?, center: Int?, distance: Int, capacity: Int = 6
): Set<K> {
    require(capacity > 0 && distance >= 0)
    val protected = if (active != null && ranks.containsKey(active)) 1 else 0
    val eligible = ranks.entries.withIndex().filter { (_, entry) ->
        entry.key != active && (center == null ||
            kotlin.math.abs(entry.value.toLong() - center.toLong()) <= distance.toLong())
    }
    val retained = eligible.sortedWith(
        compareBy<IndexedValue<Map.Entry<K, Int>>> {
            if (center == null) 0L else kotlin.math.abs(it.value.value.toLong() - center.toLong())
        }.thenByDescending { it.index }
    ).take(capacity - protected).mapTo(HashSet()) { it.value.key }
    return ranks.keys.filterTo(LinkedHashSet()) { it != active && it !in retained }
}
