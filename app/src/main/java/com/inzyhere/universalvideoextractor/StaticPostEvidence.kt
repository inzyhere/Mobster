package com.inzyhere.universalvideoextractor

/** Bounded foreground viewport evidence, not proof that a post was read.
 * Require a stable continuous exposure and ignore delayed sampling gaps.
 */
internal class StaticPostEvidence {
    private var key:String?=null
    private var last=-1L
    private var elapsed=0L
    private var reported=0L
    fun sample(now:Long,visibleKey:String?):Long? {
        if (visibleKey==null || key!=visibleKey || last<0 || now-last !in 1L..2000L) {
            key=visibleKey; last=now; elapsed=0; reported=0
            return null
        }
        elapsed=(elapsed+now-last).coerceAtMost(20_000L)
        last=now
        val seconds=elapsed/1000
        val milestone=when { seconds>=20 -> 20L; seconds>=10 -> 10L; seconds>=5 -> 5L; else -> 0L }
        if(milestone<=reported) return null
        reported=milestone
        return milestone
    }
}
