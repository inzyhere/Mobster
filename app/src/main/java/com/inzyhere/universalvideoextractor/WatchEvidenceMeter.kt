package com.inzyhere.universalvideoextractor

/** Conservative consumption measurement. All calls on the player/UI thread.
 * Resume position, seeking and buffering are not consumption. Distinct media
 * intervals are merged for completion; repeated segments cannot inflate it.
 */
internal class WatchEvidenceMeter(private val maxSampleGapMs:Long=2500L) {
    private var previousTime = -1L
    private var previousPosition = 0L
    private var previousSpeed = 1f
    private var previousPlaying = false
    private val intervals = mutableListOf<Pair<Long,Long>>()
    private var activeMs = 0L
    private var reportedSeconds = 0L
    private var completionReported = false

    fun discontinuity() {
        previousTime = -1L
        previousPlaying = false
    }

    fun sample(now:Long, position:Long, playing:Boolean, speed:Float = 1f) {
        val elapsed = now - previousTime
        val advance = position - previousPosition
        if(previousTime >= 0 && previousPlaying && playing && elapsed in 1L..maxSampleGapMs &&
            speed.isFinite() && speed in .25f..4f && speed == previousSpeed &&
            previousPosition >= 0 && advance > 0 && advance <= elapsed*speed.toDouble()+250.0) {
            activeMs = (activeMs + minOf(elapsed,(advance/speed.toDouble()).toLong())).coerceAtMost(86_400_000L)
            addInterval(previousPosition,position)
        }
        previousTime=now
        previousPosition=position
        previousSpeed=speed
        previousPlaying=playing
    }

    private fun addInterval(start:Long,end:Long) {
        var left=start
        var right=end
        val iter=intervals.iterator()
        while(iter.hasNext()) {
            val range=iter.next()
            if(range.first<=right && range.second>=left) {
                left=minOf(left,range.first)
                right=maxOf(right,range.second)
                iter.remove()
            }
        }
        if(intervals.size<128) intervals.add(left to right)
    }

    fun takeReport(force:Boolean=false,minimumSeconds:Long=5L):Long? {
        val seconds=activeMs/1000
        if(seconds<=reportedSeconds || (!force && seconds-reportedSeconds<minimumSeconds)) return null
        reportedSeconds=seconds
        return seconds
    }

    fun takeCompletion(duration:Long):Boolean {
        if(completionReported || duration<=0) return false
        val covered=intervals.sumOf { (start,end) ->
            (minOf(end,duration)-minOf(start,duration)).coerceAtLeast(0L)
        }
        if(covered.toDouble()/duration<.80) return false
        completionReported=true
        return true
    }
}
