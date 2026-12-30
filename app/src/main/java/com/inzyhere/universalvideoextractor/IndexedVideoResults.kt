package com.inzyhere.universalvideoextractor

/** Presentation rules for the server-authoritative video directory. */
internal object IndexedVideoResults {
    fun serverVideo(tab: String) = tab in setOf("All", "Videos", "Web")

    enum class Sort(val label: String) {
        RELEVANCE("Relevance"), NEWEST_LOADED("Newest (loaded)"),
        SHORTEST_LOADED("Shortest (loaded)"), LONGEST_LOADED("Longest (loaded)")
    }

    fun publicationMillis(raw: String): Long? {
        if (raw.length !in 10..40) return null
        return runCatching { java.time.Instant.parse(raw).toEpochMilli() }.getOrNull()
            ?: runCatching { java.time.OffsetDateTime.parse(raw).toInstant().toEpochMilli() }.getOrNull()
            ?: runCatching { java.time.LocalDate.parse(raw).atStartOfDay(java.time.ZoneOffset.UTC).toInstant().toEpochMilli() }.getOrNull()
    }

    fun <T> availableSorts(rows: List<T>, published: (T) -> Long?, duration: (T) -> Int): List<Sort> =
        buildList {
            add(Sort.RELEVANCE)
            if (rows.any { published(it) != null }) add(Sort.NEWEST_LOADED)
            if (rows.any { duration(it) > 0 }) {
                add(Sort.SHORTEST_LOADED)
                add(Sort.LONGEST_LOADED)
            }
        }

    fun <T> sortLoaded(rows: List<T>, mode: Sort, published: (T) -> Long?, duration: (T) -> Int): List<T> =
        when (mode) {
            Sort.RELEVANCE -> rows
            Sort.NEWEST_LOADED -> rows.sortedWith(compareBy<T> { published(it) == null }.thenByDescending { published(it) ?: 0L })
            Sort.SHORTEST_LOADED -> rows.sortedWith(compareBy<T> { duration(it) <= 0 }.thenBy { duration(it).coerceAtLeast(0) })
            Sort.LONGEST_LOADED -> rows.sortedWith(compareBy<T> { duration(it) <= 0 }.thenByDescending { duration(it).coerceAtLeast(0) })
        }

    /** Only local hints depend on recent history or previously displayed titles.
     * Native tag/mention and indexed video requests should not be restarted when
     * unrelated history changes or a background result arrives. */
    fun localSuggestionInputs(prefix: String, tab: String, history: List<String>, titles: List<String>): List<String> =
        if (serverVideo(tab) || tab == "People" || prefix.startsWith("#") ||
            prefix.startsWith("＃") || prefix.startsWith("@")) emptyList() else history + titles

    fun sameUnsubmittedPrefix(old: String, new: String, submitted: Boolean): Boolean =
        !submitted && old.trim() == new.trim()

    /** Don't transmit likely private identifiers as unsubmitted autocomplete queries. */
    fun suggestablePrefix(prefix: String): Boolean =
        prefix.length in 3..100 && prefix.none { it.isISOControl() } &&
            '@' !in prefix && !prefix.contains("://") &&
            !Regex("""(?i)\b(?:password|passkey|otp|secret|api[ -]?key|token)\s*[:=]""").containsMatchIn(prefix) &&
            !Regex("""^\+?[0-9 ()-]{7,}$""").matches(prefix)

    fun suggestionTitles(titles: List<String>, prefix: String): List<String> {
        val needle = prefix.lowercase(java.util.Locale.ROOT)
        return titles.asSequence().map { it.trim().take(120) }
            .filter { it.isNotBlank() && it.lowercase(java.util.Locale.ROOT).contains(needle) }
            .distinctBy { it.lowercase(java.util.Locale.ROOT) }.take(7).toList()
    }

    fun acceptSuggestions(prefix: String, tab: String, generation: Int, currentPrefix: String,
                          currentTab: String, currentGeneration: Int, submitted: Boolean) =
        !submitted && prefix == currentPrefix && tab == currentTab && generation == currentGeneration

    /** At most one quiet index read after the ordinary poll window. */
    fun deferredReadMillis(
        seconds: Int, alreadyRead: Boolean, firstPage: Boolean,
        hasResults: Boolean, hasMore: Boolean, discovery: String
    ): Long? {
        if (alreadyRead || !firstPage || hasResults || hasMore ||
            discovery !in setOf("discovering", "partial") || seconds !in 10..95) return null
        return seconds * 1000L
    }

    /** Keep verified ordering and the original permissions of the winning row. */
    fun <T> merge(
        indexed: List<T>, others: List<T>, blocked: Set<String>,
        url: (T) -> String, identity: (String) -> String
    ): List<T> {
        val seen = blocked.mapTo(HashSet<String>(), identity)
        return (indexed.asSequence() + others.asSequence())
            .filter { seen.add(identity(url(it))) }.toList()
    }
}
