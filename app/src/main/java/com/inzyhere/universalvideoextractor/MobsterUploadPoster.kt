package com.inzyhere.universalvideoextractor

import android.content.Context
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.util.Base64
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.ByteArrayOutputStream

/** Bound local photo decoding and strip metadata; the server validates again. */
internal object MobsterUploadPoster {
    const val MAX_BYTES = 36 * 1024
    fun encoded(bytes: ByteArray?): String? = bytes?.let {
        require(it.size in 1..MAX_BYTES)
        Base64.encodeToString(it, Base64.NO_WRAP)
    }

    /** A bounded automatic poster for an already selected local video, not a
     * remote discovery stream. Failure never prevents the underlying upload. */
    suspend fun fromVideo(context: Context, uri: Uri): ByteArray? = withContext(Dispatchers.IO) {
        require(uri.scheme == "content")
        val reader = MediaMetadataRetriever()
        try {
            reader.setDataSource(context, uri)
            val frame = reader.getScaledFrameAtTime(500_000L, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, 640, 640)
                ?: reader.getScaledFrameAtTime(0, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, 640, 640)
                ?: return@withContext null
            try {
                // An opaque letterboxed frame preserves the entire source rather than
                // cropping away a portrait video's subject to make a 16:9 card.
                val canvasBitmap = Bitmap.createBitmap(480, 270, Bitmap.Config.ARGB_8888)
                try {
                    val canvas = android.graphics.Canvas(canvasBitmap)
                    canvas.drawColor(android.graphics.Color.BLACK)
                    val scale = minOf(480f / frame.width, 270f / frame.height)
                    val w = frame.width * scale; val h = frame.height * scale
                    val rect = android.graphics.RectF((480 - w) / 2, (270 - h) / 2,
                        (480 + w) / 2, (270 + h) / 2)
                    canvas.drawBitmap(frame, null, rect, android.graphics.Paint(android.graphics.Paint.FILTER_BITMAP_FLAG))
                    for (quality in listOf(85, 70, 55, 40, 30)) {
                        val out = ByteArrayOutputStream()
                        if (canvasBitmap.compress(Bitmap.CompressFormat.JPEG, quality, out) && out.size() in 1..MAX_BYTES)
                            return@withContext out.toByteArray()
                    }
                    null
                } finally { canvasBitmap.recycle() }
            } finally { frame.recycle() }
        } catch (cancelled: kotlinx.coroutines.CancellationException) { throw cancelled }
        catch (_: Exception) { null }
        finally { runCatching { reader.release() } }
    }

    suspend fun fromUri(context: Context, uri: Uri, square: Boolean = false): ByteArray = withContext(Dispatchers.IO) {
        require(uri.scheme == "content")
        val source = ImageDecoder.createSource(context.contentResolver, uri)
        val decoded = ImageDecoder.decodeBitmap(source) { decoder, info, _ ->
            require(info.mimeType in setOf("image/jpeg", "image/png", "image/webp"))
            require(info.size.width in 1..8192 && info.size.height in 1..8192)
            decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            val factor = maxOf(1, (maxOf(info.size.width, info.size.height) + 1279) / 1280)
            decoder.setTargetSampleSize(factor)
        }
        try {
            val w = decoded.width
            val h = decoded.height
            val cropWidth = if (square) minOf(w,h) else minOf(w, (h * 16 / 9).coerceAtLeast(1))
            val cropHeight = if (square) minOf(w,h) else minOf(h, (w * 9 / 16).coerceAtLeast(1))
            val crop = Bitmap.createBitmap(decoded, (w - cropWidth) / 2, (h - cropHeight) / 2, cropWidth, cropHeight)
            try {
                for (width in listOf(640, 480, 320)) {
                    val scaled = Bitmap.createScaledBitmap(crop, width, if (square) width else width * 9 / 16, true)
                    try {
                        for (quality in listOf(85, 70, 55, 40)) {
                            val out = ByteArrayOutputStream()
                            if (scaled.compress(Bitmap.CompressFormat.JPEG, quality, out) && out.size() <= MAX_BYTES)
                                return@withContext out.toByteArray()
                        }
                    } finally { if (scaled !== crop) scaled.recycle() }
                }
            } finally { if (crop !== decoded) crop.recycle() }
        } finally { decoded.recycle() }
        error("Artwork exceeds size limit.")
    }
}

internal fun JSONObject.withCustomPoster(bytes: ByteArray?): JSONObject = apply {
    MobsterUploadPoster.encoded(bytes)?.let { put("customThumbnail", it) }
}
