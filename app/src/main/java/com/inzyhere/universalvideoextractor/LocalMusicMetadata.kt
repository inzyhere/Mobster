package com.inzyhere.universalvideoextractor

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.MediaMetadataRetriever
import android.net.Uri

internal data class LocalMusicMetadata(val title: String, val artist: String, val album: String, val artwork: Bitmap?)

/** Call on IO; decode a bounded artwork bitmap rather than loading full-resolution covers. */
internal fun readLocalMusicMetadata(context: Context, uri: Uri): LocalMusicMetadata? {
    if (uri.scheme !in setOf("content", "file")) return null
    val retriever = MediaMetadataRetriever()
    return try {
        retriever.setDataSource(context, uri)
        val title = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_TITLE).orEmpty().take(300)
        val artist = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ARTIST).orEmpty().take(200)
        val album = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ALBUM).orEmpty().take(200)
        val artwork = runCatching {
            val bytes = retriever.embeddedPicture ?: return@runCatching null
            if (bytes.size > 8 * 1024 * 1024) return@runCatching null
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
            if (bounds.outWidth <= 0 || bounds.outHeight <= 0) return@runCatching null
            var sample = 1
            while (maxOf(bounds.outWidth, bounds.outHeight) / sample > 768) sample *= 2
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size, BitmapFactory.Options().apply { inSampleSize = sample })
        }.getOrNull()
        LocalMusicMetadata(title, artist, album, artwork)
    } catch (_: Exception) { null }
    finally { runCatching { retriever.release() } }
}
