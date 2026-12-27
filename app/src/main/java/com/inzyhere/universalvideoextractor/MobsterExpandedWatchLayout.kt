package com.inzyhere.universalvideoextractor

/** Maintain a normal 16:9 control viewport for wide videos instead of
 * compressing the entire player to cinema aspect ratio. Taller content can
 * still expand within the existing bounded window. Media3 FIT preserves
 * the actual source's aspect ratio; this only sizes the containing surface.
 */
internal fun mobsterExpandedWatchHeight(width: Float, height: Float, sourceAspect: Float, header: Float): Float {
    val w = width.takeIf { it.isFinite() && it > 0f } ?: 0f
    val h = height.takeIf { it.isFinite() && it > 0f } ?: 0f
    val ratio = sourceAspect.takeIf { it.isFinite() && it > 0f }
        ?.coerceIn(9f / 16f, 16f / 9f) ?: (16f / 9f)
    val top = header.takeIf { it.isFinite() && it > 0f } ?: 0f
    return minOf(w / ratio, h * .62f, (h - top).coerceAtLeast(0f))
}
