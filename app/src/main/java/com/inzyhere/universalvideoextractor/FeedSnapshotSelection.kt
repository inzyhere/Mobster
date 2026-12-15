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
    val before=ArrayDeque<R>()
    val after=ArrayList<R>(limit)
    var anchor:R?=null
    var previous=start-1
    var next=start
    // Reserve a small backward history while prioritizing the current item.
    while(previous>=0 && before.size<limit/4) {
        select(rows[previous--])?.let { before.addFirst(it) }
    }
    while(next<rows.size && before.size+after.size<limit) {
        select(rows[next++])?.let { row ->
            if(anchor==null) anchor=row
            after.add(row)
        }
    }
    while(previous>=0 && before.size+after.size<limit) {
        select(rows[previous--])?.let { before.addFirst(it) }
    }
    return FeedSnapshotSelection(before.toList()+after,anchor ?: before.lastOrNull())
}
