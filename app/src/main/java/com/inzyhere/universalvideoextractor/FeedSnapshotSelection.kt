package com.inzyhere.universalvideoextractor

/** Materialize only a bounded restorable window, not a copy of the entire feed.
 * Selectors can omit transient/live/private entries without losing the nearest
 * eligible anchor. The source order is the displayed order, not fetch order.
 */
internal data class FeedSnapshotSelection<T>(val rows:List<T>,val anchor:T?)

internal fun <T,R> selectFeedSnapshot(rows:List<T>, anchorIndex:Int, limit:Int,
                                       select:(T)->R?):FeedSnapshotSelection<R> {
    require(limit>0)
    if(rows.isEmpty()) return FeedSnapshotSelection(emptyList(),null)
    val start=anchorIndex.coerceIn(0,rows.lastIndex)
    val before=ArrayList<R>(limit)
    val after=ArrayList<R>(limit)
    var anchor:R?=null
    var previous=start-1
    var next=start
    // Reserve a small backward history while prioritizing the current item.
    while(previous>=0 && before.size<limit/4) {
        select(rows[previous--])?.let { before.add(it) }
    }
    while(next<rows.size && before.size+after.size<limit) {
        select(rows[next++])?.let { row ->
            if(anchor==null) anchor=row
            after.add(row)
        }
    }
    while(previous>=0 && before.size+after.size<limit) {
        select(rows[previous--])?.let { before.add(it) }
    }
    return FeedSnapshotSelection(before.asReversed()+after,anchor ?: before.firstOrNull())
}

/** Keep a bounded warm navigation window containing the visible native row.
 * Only retain the forward continuation if every row through the fetched tail
 * remains represented; otherwise reopening must revalidate from page one.
 */
internal data class WarmFeedWindow<T>(val rows: List<T>, val includesTail: Boolean)

internal fun <T> selectWarmFeedWindow(rows: List<T>, anchorIndex: Int?, limit: Int): WarmFeedWindow<T> {
    require(limit > 0)
    val lastStart = (rows.size - limit).coerceAtLeast(0)
    val start = if (anchorIndex != null && anchorIndex in rows.indices)
        (anchorIndex - limit / 4).coerceIn(0, lastStart) else lastStart
    val end = start + minOf(limit, rows.size - start)
    return WarmFeedWindow(rows.subList(start, end).toList(), end == rows.size)
}
