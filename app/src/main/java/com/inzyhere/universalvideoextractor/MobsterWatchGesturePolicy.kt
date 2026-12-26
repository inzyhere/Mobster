package com.inzyhere.universalvideoextractor

internal enum class MobsterWatchGesture { ENTER_FULLSCREEN, EXIT_FULLSCREEN, MINIMIZE, KEEP_WATCH }

internal fun mobsterWatchGesture(fullscreen: Boolean, verticalDp: Float, velocityDp: Float): MobsterWatchGesture {
    if (!verticalDp.isFinite() || !velocityDp.isFinite()) return MobsterWatchGesture.KEEP_WATCH
    val up = verticalDp <= -56f || (verticalDp < -16f && velocityDp <= -700f)
    val down = verticalDp >= 56f || (verticalDp > 16f && velocityDp >= 700f)
    return when {
        fullscreen && down -> MobsterWatchGesture.EXIT_FULLSCREEN
        !fullscreen && up -> MobsterWatchGesture.ENTER_FULLSCREEN
        !fullscreen && down -> MobsterWatchGesture.MINIMIZE
        else -> MobsterWatchGesture.KEEP_WATCH
    }
}

internal fun mobsterContinuousZoom(current: Float, factor: Float): Float =
    if (!current.isFinite() || !factor.isFinite() || factor <= 0f) 1f
    else (current * factor).coerceIn(1f, 3f)

/** A larger lift yields a smaller time delta per horizontal pixel. */
internal fun mobsterFineSeek(position: Long, deltaX: Float, width: Float, durationMs: Long, liftDp: Float): Long {
    if (width <= 0f || !width.isFinite() || !deltaX.isFinite() || durationMs <= 0L) return position.coerceAtLeast(0L)
    val gain = when { liftDp >= 96f -> .1; liftDp >= 48f -> .25; liftDp >= 24f -> .5; else -> 1.0 }
    val delta = (deltaX.toDouble() / width * durationMs * gain).toLong()
    return mobsterSeekTarget(position, durationMs, delta)
}

/** Clamp seek math without treating an unknown Media3 duration as a real endpoint. */
internal fun mobsterSeekTarget(positionMs: Long, durationMs: Long, deltaMs: Long): Long {
    val start = positionMs.coerceAtLeast(0L)
    val target = if (deltaMs > 0L && start > Long.MAX_VALUE - deltaMs) Long.MAX_VALUE
        else (start + deltaMs).coerceAtLeast(0L)
    return if (durationMs > 0L) target.coerceAtMost(durationMs) else target
}

internal fun mobsterSeekFraction(fraction: Float, durationMs: Long): Long {
    if (!fraction.isFinite() || durationMs <= 0L) return 0L
    return (fraction.coerceIn(0f, 1f).toDouble() * durationMs).toLong().coerceIn(0L, durationMs)
}
