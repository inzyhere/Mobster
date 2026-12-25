package com.inzyhere.universalvideoextractor

import java.util.UUID

/** Independent, occurrence-keyed playback timeline. The service owns the only live copy. */
internal data class MusicOccurrence<T>(val id: String, val track: T)

internal data class MusicTimeline<T>(
    val current: MusicOccurrence<T>,
    val past: List<MusicOccurrence<T>> = emptyList(),
    val upcoming: List<MusicOccurrence<T>> = emptyList(),
    val shuffle: Boolean = false,
    val repeatMode: Int = 0,
    val unshuffledOrder: List<String> = emptyList(),
    val sessionId: String = UUID.randomUUID().toString()
) {
    fun select(id: String): MusicTimeline<T> {
        val index = upcoming.indexOfFirst { it.id == id }
        if (index < 0) return this
        return copy(current = upcoming[index], past = (past + current + upcoming.take(index)).takeLast(100),
            upcoming = upcoming.drop(index + 1))
    }

    fun selectPast(id: String): MusicTimeline<T> {
        val index = past.indexOfFirst { it.id == id }
        if (index < 0) return this
        return copy(current = past[index], past = past.take(index),
            upcoming = past.drop(index + 1) + current + upcoming)
    }

    fun next(): MusicTimeline<T> {
        if (upcoming.isNotEmpty()) return select(upcoming.first().id)
        if (repeatMode != 2 || past.isEmpty()) return this
        val cycle = past + current
        return copy(current = cycle.first(), past = emptyList(), upcoming = cycle.drop(1))
    }

    fun previous(): MusicTimeline<T> = if (past.isEmpty()) this else
        copy(current = past.last(), past = past.dropLast(1), upcoming = listOf(current) + upcoming)

    fun move(id: String, target: Int): MusicTimeline<T> {
        val from = upcoming.indexOfFirst { it.id == id }
        if (from < 0 || target !in upcoming.indices || from == target) return this
        val items = upcoming.toMutableList()
        items.add(target, items.removeAt(from))
        return copy(upcoming = items)
    }

    fun enqueue(track: T, playNext: Boolean): MusicTimeline<T> {
        if (upcoming.size >= 100 || past.size + upcoming.size >= 200) return this
        val entry = MusicOccurrence(UUID.randomUUID().toString(), track)
        val order = if (shuffle) {
            if (playNext) listOf(entry.id) + unshuffledOrder else unshuffledOrder + entry.id
        } else unshuffledOrder
        return copy(upcoming = if (playNext) listOf(entry) + upcoming else upcoming + entry,
            unshuffledOrder = order.take(200))
    }

    fun remove(id: String): Pair<MusicTimeline<T>, Removed<T>?> {
        val index = upcoming.indexOfFirst { it.id == id }
        if (index < 0) return this to null
        return copy(upcoming = upcoming.filterNot { it.id == id }) to Removed(upcoming[index], index)
    }

    fun undo(removed: Removed<T>): MusicTimeline<T> {
        if ((past + current + upcoming).any { it.id == removed.entry.id } || upcoming.size >= 100) return this
        val items = upcoming.toMutableList()
        items.add(removed.index.coerceIn(0, items.size), removed.entry)
        return copy(upcoming = items)
    }

    fun toggleShuffle(randomize: (List<MusicOccurrence<T>>) -> List<MusicOccurrence<T>> = { it.shuffled() }): MusicTimeline<T> {
        return if (!shuffle) copy(shuffle = true, unshuffledOrder = upcoming.map { it.id }, upcoming = randomize(upcoming))
        else {
            val positions = unshuffledOrder.withIndex().associate { it.value to it.index }
            copy(shuffle = false, unshuffledOrder = emptyList(), upcoming = upcoming.sortedBy { positions[it.id] ?: Int.MAX_VALUE })
        }
    }

    fun cycleRepeat() = copy(repeatMode = (repeatMode + 1) % 3)

    data class Removed<T>(val entry: MusicOccurrence<T>, val index: Int)

    companion object {
        fun <T> start(track: T, queue: List<T>): MusicTimeline<T> =
            MusicTimeline(MusicOccurrence(UUID.randomUUID().toString(), track),
                upcoming = queue.take(100).map { MusicOccurrence(UUID.randomUUID().toString(), it) })
    }
}
