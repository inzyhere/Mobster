package com.inzyhere.universalvideoextractor

import java.text.Normalizer
import java.util.Locale

/** Shared engagement-profile signals, evaluated locally; no history sent to search servers. */
internal object IndexedVideoRanking {
    private val tokenPattern = Regex("[\\p{L}\\p{M}\\p{N}]+")
    private val stopWords = setOf("the", "and", "for", "with", "from", "video", "watch", "online", "full", "official", "episode", "season")
    private fun normalized(value: String): String =
        Normalizer.normalize(value.trim(), Normalizer.Form.NFKC).lowercase(Locale.ROOT)

    private fun words(value: String): Set<String> = tokenPattern.findAll(normalized(value.take(2048)))
        .map { it.value }.filter { it.length >= 2 && it !in stopWords }.toSet()

    private val weights = mapOf(
        "watched_titles" to 2.0, "liked_titles" to 4.0, "saved_titles" to 4.0,
        "searched_queries" to 2.0, "disliked_titles" to -5.0, "skipped_titles" to -2.0
    )

    internal data class Signals(
        val history: Map<String, List<String>> = emptyMap(),
        val creators: Map<String, Double> = emptyMap(),
        val followed: Set<String> = emptySet(),
        val blocked: Set<String> = emptySet(),
        val strength: Double = .65
    )

    internal fun <T> rank(
        rows: List<T>, query: String, signals: Signals,
        relevance: (T) -> Int, title: (T) -> String,
        creator: (T) -> String, url: (T) -> String
    ): List<T> {
        val eligible = rows.filterNot { url(it) in signals.blocked }
        val strength = signals.strength.takeIf { it.isFinite() }?.coerceIn(0.0, 1.0) ?: 0.0
        if (strength == 0.0) return eligible.sortedByDescending(relevance)
        val queryWords = words(query)
        val interests = mutableMapOf<String, Double>()
        for ((key, weight) in weights) {
            // Repeated copies of one search/event must not overwhelm other signals.
            val recent = signals.history[key].orEmpty().takeLast(30).asReversed()
                .filterNot { normalized(it) == normalized(query) }
                .distinctBy(::normalized).asReversed()
            recent.forEachIndexed { index, value ->
                val decay = .5 + .5 * (index + 1).toDouble() / recent.size
                for (word in words(value) - queryWords)
                    interests[word] = ((interests[word] ?: 0.0) + weight * decay).coerceIn(-12.0, 12.0)
            }
        }
        val affinity = signals.creators.entries.take(500)
            .filter { it.key.isNotBlank() && it.value.isFinite() }
            .associate { normalized(it.key) to it.value.coerceIn(-8.0, 8.0) }
        val followed = signals.followed.take(500).map(::normalized).toSet()
        val scores = eligible.map { item ->
            val name = normalized(creator(item))
            val overlap = words(title(item) + " " + creator(item)).sumOf { interests[it] ?: 0.0 }
            val creatorScore = if (name.isBlank()) 0.0 else (affinity[name] ?: 0.0) +
                if (name in followed) 4.0 else 0.0
            item to strength * (overlap.coerceIn(-24.0, 24.0) + creatorScore)
        }
        // Stable sort: only reorder equal query tiers, never undo query relevance.
        return scores.sortedWith(compareByDescending<Pair<T, Double>> { relevance(it.first) }
            .thenByDescending { it.second }).map { it.first }
    }
}
