package com.inzyhere.universalvideoextractor

import android.media.MediaDataSource
import android.media.MediaMetadataRetriever
import androidx.compose.runtime.*
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.net.URL
import javax.net.ssl.HttpsURLConnection

/** Sample only a bounded number of ranges. Never put a grant into a disk cache. */
private class PosterSource(val url: URL) : MediaDataSource() {
    private var start = -1L
    private var length = -1L
    private var block = ByteArray(0)
    private var remaining = 6
    private fun fetch(offset: Long) {
        check(remaining-- > 0)
        val http = url.openConnection() as HttpsURLConnection
        try {
            http.instanceFollowRedirects = false
            http.connectTimeout = 4000
            http.readTimeout = 4000
            http.setRequestProperty("Range", "bytes=$offset-${offset + 131071}")
            check(http.responseCode == 206)
            length = http.getHeaderField("Content-Range").substringAfterLast('/').toLong()
            check(http.contentLengthLong in 1L..131072L)
            block = ByteArray(http.contentLengthLong.toInt())
            java.io.DataInputStream(http.inputStream).use { it.readFully(block) }
            start = offset
        } finally { http.disconnect() }
    }
    override fun getSize(): Long {
        if (length < 0) fetch(0)
        return length
    }
    override fun readAt(position: Long, buffer: ByteArray, offset: Int, size: Int): Int {
        if (position < 0 || position >= getSize()) return -1
        if (position < start || position >= start + block.size) fetch(position)
        val from = (position - start).toInt()
        val count = minOf(block.size - from, size)
        block.copyInto(buffer, offset, from, from + count)
        return count
    }
    override fun close() { block = ByteArray(0) }
}

@Composable
internal fun nativePoster(reference: String): android.graphics.Bitmap? {
    val owner by MobsterSession.accountId.collectAsState()
    val poster by produceState<android.graphics.Bitmap?>(null, owner, reference) {
        value = null
        val user = owner ?: return@produceState
        try {
            val grant = MobsterCommunityMedia.grant(user, reference.substringAfterLast('/'), "/assets/" in reference)
            val frame = withContext(Dispatchers.IO) {
                val reader = MediaMetadataRetriever()
                try {
                    reader.setDataSource(PosterSource(URL(grant.getString("url"))))
                    reader.getScaledFrameAtTime(0, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, 720, 720)
                } finally { reader.release() }
            }
            if (MobsterSession.accountId.value == user) value = frame
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { /* Unsupported ranges leave the play affordance visible. */ }
    }
    return poster
}
