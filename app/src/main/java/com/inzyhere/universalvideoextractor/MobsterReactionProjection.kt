package com.inzyhere.universalvideoextractor

/** In-flight visual intent only. The canonical row, library and outbox retain
 * server-confirmed state. Never fabricate an unavailable counter. */
internal data class MobsterReactionProjection(val liked: Boolean, val disliked: Boolean, val count: Long?) {
    fun withIntent(action: String?): MobsterReactionProjection {
        if (action != "like" && action != "dislike" && action != "none") return this
        val nextLiked = action == "like"
        val nextDisliked = action == "dislike"
        val nextCount = count?.let { current ->
            val base = current.coerceAtLeast(0L)
            when {
                nextLiked == liked -> base
                nextLiked -> if (base == Long.MAX_VALUE) base else base + 1
                else -> (base - 1).coerceAtLeast(0L)
            }
        }
        return MobsterReactionProjection(nextLiked, nextDisliked, nextCount)
    }
}
