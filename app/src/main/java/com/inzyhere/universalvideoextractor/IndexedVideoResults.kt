package com.inzyhere.universalvideoextractor

/** Submission and presentation rules shared by the mixed video search surfaces. */
internal object IndexedVideoResults {
    fun mixed(tab: String) = tab == "All" || tab == "Videos"

    fun submitAlongside(tab: String, configured: Boolean, append: Boolean, attempt: Int) =
        configured && mixed(tab) && !append && attempt == 0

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
