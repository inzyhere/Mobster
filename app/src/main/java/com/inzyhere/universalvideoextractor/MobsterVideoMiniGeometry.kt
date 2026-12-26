package com.inzyhere.universalvideoextractor

internal data class MobsterVideoMiniSize(val width: Float, val height: Float)

/** Width and height are already inset and restricted to visible application bounds. */
internal fun mobsterVideoMiniSize(width: Float, height: Float, aspect: Float, large: Boolean): MobsterVideoMiniSize {
    val w = width.coerceAtLeast(0f)
    val h = height.coerceAtLeast(0f)
    val ratio = aspect.takeIf { it.isFinite() && it > 0f }?.coerceIn(9f / 16f, 21f / 9f) ?: (16f / 9f)
    val maxWidth = minOf(w * (if (large) .72f else .52f), if (large) 320f else 224f)
    val maxHeight = h * (if (large) .45f else .32f)
    val actualWidth = minOf(maxWidth, maxHeight * ratio)
    return MobsterVideoMiniSize(actualWidth, actualWidth / ratio)
}

/** Normalized coordinates remain stable after rotation and resizing. */
internal fun mobsterMiniAnchor(current: Float, deltaPx: Float, travelPx: Float): Float {
    if (travelPx <= 0f || !travelPx.isFinite() || !deltaPx.isFinite()) return current
    return (current + deltaPx / travelPx).coerceIn(0f, 1f)
}

/** A deliberate quick horizontal fling at an edge, not ordinary positioning, hides the mini. */
internal fun mobsterMiniHideSide(anchor: Float, displacementDp: Float, velocityDp: Float): Int {
    if (!anchor.isFinite() || !displacementDp.isFinite() || !velocityDp.isFinite()) return 0
    return when {
        anchor <= .12f && displacementDp < -28f && velocityDp < -900f -> -1
        anchor >= .88f && displacementDp > 28f && velocityDp > 900f -> 1
        else -> 0
    }
}
