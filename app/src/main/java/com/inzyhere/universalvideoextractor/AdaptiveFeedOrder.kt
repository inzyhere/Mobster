package com.inzyhere.universalvideoextractor

/** Keep every exposed row and its prepared neighbours in their current order.
 * Reconcile again at commit time: a user can scroll while ranking is running.
 */
internal fun protectedFeedPrefix(previous:List<String>, observed:Set<String>, ahead:Int=0):List<String> {
    val last=previous.indexOfLast { it in observed }
    return if(last<0) emptyList() else previous.take((last+1+ahead.coerceAtLeast(0)).coerceAtMost(previous.size))
}

/** Only replace the ranked window. Never resurrect removed candidates or
 * reorder the prefix that became visible while the ranker was executing. */
internal fun applyAdaptiveFeedOrder(current:List<String>, protected:List<String>,
                                   window:List<String>, ranked:List<String>):List<String> {
    val allowed=current.toHashSet()
    val fixed=protected.filter { it in allowed }.distinct()
    val fixedSet=fixed.toHashSet()
    val windowSet=window.toHashSet()
    val ordered=ranked.filter { it in allowed && it in windowSet && it !in fixedSet }.distinct()
    return fixed+ordered+current.filter { it !in fixedSet && it !in windowSet }.distinct()
}
