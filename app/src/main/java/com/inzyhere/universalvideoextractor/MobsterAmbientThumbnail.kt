package com.inzyhere.universalvideoextractor

import android.graphics.drawable.BitmapDrawable
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import coil.imageLoader
import coil.request.ImageRequest
import coil.request.SuccessResult
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Soft ambient light sampled from a small artwork decode, not a full-size GPU blur. */
@Composable
internal fun Modifier.mobsterAmbientThumbnail(thumbnail: String, localArtwork: android.graphics.Bitmap? = null): Modifier {
    val context = LocalContext.current
    val surface = MaterialTheme.colorScheme.surface
    val dark = surface.luminance() < 0.4f
    val colors by produceState<List<Color>>(emptyList(), thumbnail, context, surface, localArtwork) {
        value = emptyList()
        if (localArtwork == null && !thumbnail.startsWith("https://") && !thumbnail.startsWith("http://")) return@produceState
        try {
            val bitmap = localArtwork ?: run {
                val request = ImageRequest.Builder(context)
                    .data(thumbnail).size(32, 24).allowHardware(false).build()
                val drawable = (context.imageLoader.execute(request) as? SuccessResult)?.drawable
                (drawable as? BitmapDrawable)?.bitmap ?: return@produceState
            }
            value = withContext(Dispatchers.Default) {
                if (bitmap.isRecycled || bitmap.width < 2 || bitmap.height < 1) emptyList()
                else (0..1).map { half ->
                    var r = 0L; var g = 0L; var b = 0L; var count = 0L
                    val start = bitmap.width * half / 2
                    val end = bitmap.width * (half + 1) / 2
                    for (y in bitmap.height / 2 until bitmap.height step (bitmap.height / 12).coerceAtLeast(1)) {
                        for (x in start until end step (bitmap.width / 16).coerceAtLeast(1)) {
                            val pixel = bitmap.getPixel(x, y)
                            if (android.graphics.Color.alpha(pixel) < 128) continue
                            r += android.graphics.Color.red(pixel)
                            g += android.graphics.Color.green(pixel)
                            b += android.graphics.Color.blue(pixel)
                            count++
                        }
                    }
                    if (count == 0L) surface else Color(
                        red = (r.toDouble() / count / 255.0).toFloat(),
                        green = (g.toDouble() / count / 255.0).toFloat(),
                        blue = (b.toDouble() / count / 255.0).toFloat()
                    )
                }
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            // Artwork failure must never affect video loading.
        }
    }
    return drawBehind {
        if (colors.size == 2 && size.width > 0f && size.height > 0f) {
            val radius = maxOf(size.width * 0.64f, 110.dp.toPx())
            val opacity = if (dark) 0.24f else 0.16f
            colors.forEachIndexed { index, color ->
                drawRect(Brush.radialGradient(
                    colors = listOf(color.copy(alpha = opacity), color.copy(alpha = 0f)),
                    center = Offset(size.width * (if (index == 0) 0.22f else 0.78f), -12.dp.toPx()),
                    radius = radius
                ))
            }
        }
    }
}
