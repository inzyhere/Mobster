package com.inzyhere.universalvideoextractor

/** Strict validation for a single open-ended byte range on an immutable audio object. */
internal object NativeAudioRange {
    private val pattern = Regex("bytes ([0-9]+)-([0-9]+)/([0-9]+)")
    fun totalForResume(header: String?, offset: Long, length: Long, cap: Long): Long? {
        val match = pattern.matchEntire(header.orEmpty()) ?: return null
        val start = match.groupValues[1].toLongOrNull() ?: return null
        val end = match.groupValues[2].toLongOrNull() ?: return null
        val total = match.groupValues[3].toLongOrNull() ?: return null
        if (offset <= 0L || start != offset || total !in 1..cap ||
            start >= total || end != total - 1 || length != total - start) return null
        return total
    }
}
