package com.inzyhere.universalvideoextractor

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorSpace
import android.graphics.Paint
import android.graphics.Rect
import java.io.ByteArrayOutputStream

/** Canonical photo transport: render into opaque 256px sRGB and encode fresh
 * pixels. Some gallery images/Android encoders preserve a wide-gamut ICC APP2
 * marker even after Bitmap.compress; the strict server rejects those JPEGs. */
internal object MobsterProfileJpeg {
    const val MAX_BYTES = 45 * 1024

    fun encode(photo: Bitmap): ByteArray {
        require(!photo.isRecycled && photo.width > 0 && photo.height > 0)
        val target = Bitmap.createBitmap(256, 256, Bitmap.Config.ARGB_8888, false,
            ColorSpace.get(ColorSpace.Named.SRGB))
        try {
            val edge = minOf(photo.width, photo.height)
            val left = (photo.width - edge) / 2
            val top = (photo.height - edge) / 2
            Canvas(target).apply {
                drawColor(Color.WHITE)
                drawBitmap(photo, Rect(left, top, left + edge, top + edge),
                    Rect(0, 0, 256, 256), Paint(Paint.FILTER_BITMAP_FLAG))
            }
            for (quality in listOf(85, 75, 65, 50, 35)) {
                val out = ByteArrayOutputStream()
                check(target.compress(Bitmap.CompressFormat.JPEG, quality, out))
                val clean = stripMetadata(out.toByteArray())
                if (clean.size in 4..MAX_BYTES) return clean
            }
            error("Profile photo too large")
        } finally {
            target.recycle()
        }
    }

    // Input is our own re-encoded JPEG, never the original gallery bytes.
    // Keep structural markers and the compressed scan exactly intact; strip
    // metadata application/comment segments before the first scan.
    internal fun stripMetadata(jpeg: ByteArray): ByteArray {
        require(jpeg.size >= 4)
        fun unsigned(i: Int) = jpeg[i].toInt() and 255
        require(unsigned(0) == 255 && unsigned(1) == 216 &&
            unsigned(jpeg.size - 2) == 255 && unsigned(jpeg.size - 1) == 217)
        val out = ByteArrayOutputStream(jpeg.size)
        out.write(jpeg, 0, 2)
        var i = 2
        while (i + 3 < jpeg.size) {
            val start = i
            require(unsigned(i++) == 255)
            while (i < jpeg.size && unsigned(i) == 255) i++
            require(i + 2 < jpeg.size)
            val marker = unsigned(i++)
            require(marker !in setOf(0, 216, 217) && marker !in 208..215)
            val length = unsigned(i) * 256 + unsigned(i + 1)
            require(length >= 2 && i + length <= jpeg.size)
            if (marker == 218) {
                // Platform encoder's own scan data, not a user-supplied stream.
                out.write(jpeg, start, jpeg.size - start)
                return out.toByteArray()
            }
            val next = i + length
            if (!(marker in 225..239 && marker != 238) && marker != 254)
                out.write(jpeg, start, next - start)
            i = next
        }
        throw IllegalArgumentException("Invalid encoded JPEG")
    }
}
