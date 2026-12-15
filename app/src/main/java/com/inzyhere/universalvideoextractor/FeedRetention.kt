package com.inzyhere.universalvideoextractor

/** Exact recent identities, not a probabilistic filter that can hide new content.
 * The bound intentionally allows very old items to recur after ledger eviction.
 */
internal class RetiredFeedIdentities(private val capacity:Int=4096) {
    init { require(capacity>0) }
    private val keys=LinkedHashSet<String>()
    operator fun contains(key:String):Boolean = key in keys
    val size:Int get()=keys.size
    fun retire(key:String) {
        keys.remove(key)
        keys.add(key)
        while(keys.size>capacity) keys.remove(keys.first())
    }
}

/** Only retire rows strictly behind the current viewport, retaining back-scroll
 * history. Never drop an unseen tail simply to meet a nominal row count.
 */
internal fun retiredHomePrefix(order:List<String>, visible:Set<String>,
                               threshold:Int=512, keepBehind:Int=128):List<String> {
    require(threshold>0 && keepBehind>=0)
    if(order.size<=threshold || visible.isEmpty()) return emptyList()
    val first=order.indexOfFirst { it in visible }
    if(first<=keepBehind) return emptyList()
    return order.take(first-keepBehind)
}

/** Retain only recent bounded page-cache keys, with deterministic tie breaking. */
internal fun retainedPageCacheKeys(entries:Map<String,Long>,now:Long,
                                   limit:Int=8,ttl:Long=900_000L):Set<String> {
    require(limit>0 && ttl>=0)
    return entries.entries.asSequence().filter { (_,at)->at>0 && now>=at && now-at<=ttl }
        .sortedWith(compareByDescending<Map.Entry<String,Long>> { it.value }.thenBy { it.key })
        .take(limit).map { it.key }.toSet()
}

// Pager compaction may only run at a settled anchor. Keep all unseen rows
// and use an absolute base index for decoder/engagement continuity.
internal fun retiredPagerPrefixCount(size: Int, current: Int, settled: Int,
                                    target: Int, scrolling: Boolean, pressure: Boolean): Int {
    val threshold = if (pressure) 128 else 512
    val keepBehind = if (pressure) 32 else 128
    if (scrolling || current != settled || current != target ||
        current !in 0 until size || size <= threshold) return 0
    return (current - keepBehind).coerceAtLeast(0)
}
