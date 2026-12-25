package com.inzyhere.universalvideoextractor

/** Parse only a lyrics file explicitly selected by the user. No network lyric lookup. */
internal object MobsterLocalLyrics {
    data class Line(val atMs: Long?, val text: String)
    private val timestamp = Regex("^\\[(\\d{1,3}):(\\d{2})(?:[.:](\\d{1,3}))?\\]")
    private val metadata = Regex("^\\[[a-zA-Z]+:.*]$")

    fun parse(raw: String): List<Line> {
        if (raw.length > 128_000 || raw.any { it.isISOControl() && it !in setOf('\n', '\r', '\t') }) return emptyList()
        val lines = ArrayList<Line>()
        for (source in raw.removePrefix("\uFEFF").lineSequence()) {
            var content = source.trim()
            if (content.isBlank() || metadata.matches(content)) continue
            val marks = ArrayList<Long>()
            while (true) {
                val match = timestamp.find(content) ?: break
                val min = match.groupValues[1].toLong()
                val sec = match.groupValues[2].toLong()
                if (sec >= 60) break
                val fraction = match.groupValues[3].padEnd(3, '0').toLongOrNull() ?: 0L
                marks.add(min * 60_000 + sec * 1_000 + fraction)
                content = content.substring(match.range.last + 1).trim()
            }
            if (content.isBlank()) continue
            if (marks.isEmpty()) lines.add(Line(null, content.take(500)))
            else marks.forEach { lines.add(Line(it, content.take(500))) }
            if (lines.size >= 2_000) break
        }
        return if (lines.any { it.atMs != null }) lines.filter { it.atMs != null }.sortedBy { it.atMs }.take(2_000)
        else lines.take(2_000)
    }

    fun activeIndex(lines: List<Line>, positionMs: Long): Int =
        lines.indexOfLast { it.atMs?.let { time -> time <= positionMs } == true }
}
