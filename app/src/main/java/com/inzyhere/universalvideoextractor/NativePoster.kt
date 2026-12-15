package com.inzyhere.universalvideoextractor

import android.graphics.Bitmap
import android.media.MediaDataSource
import android.media.MediaMetadataRetriever
import android.os.SystemClock
import android.util.LruCache
import androidx.compose.runtime.*
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import java.net.URL
import javax.net.ssl.HttpsURLConnection

private const val POSTER_BLOCK_BYTES = 512 * 1024
private const val POSTER_MAX_REQUESTS = 24

/** Bounded random access for both front-indexed and tail-indexed videos.
 * Grant URLs are never cached on disk and redirects are not followed.
 */
private class PosterSource(private val url: URL) : MediaDataSource() {
    private var length = -1L
    private var remaining = POSTER_MAX_REQUESTS
    private var closed = false
    private val blocks = object : LinkedHashMap<Long, ByteArray>(4, .75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<Long, ByteArray>?): Boolean = size > 4
    }

    private fun fetch(offset: Long): ByteArray {
        check(!closed && remaining-- > 0)
        check(url.protocol == "https" && url.userInfo == null && url.ref == null)
        val end = if (length > 0L) minOf(length - 1L, offset + POSTER_BLOCK_BYTES - 1L)
            else offset + POSTER_BLOCK_BYTES - 1L
        val http = url.openConnection() as HttpsURLConnection
        try {
            http.instanceFollowRedirects = false
            http.connectTimeout = 5000
            http.readTimeout = 5000
            http.setRequestProperty("Accept-Encoding", "identity")
            http.setRequestProperty("Range", "bytes=$offset-$end")
            val code = http.responseCode
            val expected: Long
            if (code == 206) {
                val range = Regex("bytes (\\d+)-(\\d+)/(\\d+)").matchEntire(
                    http.getHeaderField("Content-Range").orEmpty()) ?: error("Invalid media range")
                val start = range.groupValues[1].toLong()
                val last = range.groupValues[2].toLong()
                val total = range.groupValues[3].toLong()
                check(start == offset && last in start..end && total > last)
                check(length < 0L || length == total)
                length = total
                expected = last - start + 1L
            } else if (code == 200 && offset == 0L && http.contentLengthLong in 1L..POSTER_BLOCK_BYTES.toLong()) {
                // A small complete file is safe even when the provider ignores Range.
                length = http.contentLengthLong
                expected = length
            } else error("Media range unavailable")
            check(expected in 1L..POSTER_BLOCK_BYTES.toLong())
            check(http.contentLengthLong < 0 || http.contentLengthLong == expected)
            return ByteArray(expected.toInt()).also { bytes ->
                java.io.DataInputStream(http.inputStream).use { it.readFully(bytes) }
                blocks[offset] = bytes
            }
        } finally { http.disconnect() }
    }

    @Synchronized override fun getSize(): Long {
        if (length < 0) fetch(0)
        return length
    }

    @Synchronized override fun readAt(position: Long, buffer: ByteArray, offset: Int, size: Int): Int {
        if (size == 0) return 0
        if (position < 0 || position >= getSize()) return -1
        val aligned = position / POSTER_BLOCK_BYTES * POSTER_BLOCK_BYTES
        val block = blocks[aligned] ?: fetch(aligned)
        val from = (position - aligned).toInt()
        if (from >= block.size) return -1
        val count = minOf(block.size - from, size)
        block.copyInto(buffer, offset, from, from + count)
        return count
    }

    @Synchronized override fun close() { closed = true; blocks.clear() }
}

private object NativePosterMemory {
    data class Entry(val frame: Bitmap, val expiresAt: Long)
    private val cache = object : LruCache<String, Entry>(8 * 1024 * 1024) {
        override fun sizeOf(key: String, value: Entry): Int = value.frame.allocationByteCount
    }
    val slots = Semaphore(2)
    fun get(key: String): Bitmap? = cache.get(key)?.takeIf { it.expiresAt > SystemClock.elapsedRealtime() }?.frame
    fun put(key: String, frame: Bitmap) {
        cache.put(key, Entry(frame, SystemClock.elapsedRealtime() + 60_000L))
    }
}

@Composable
internal fun nativePoster(reference: String): Bitmap? {
    val owner by MobsterSession.accountId.collectAsState()
    val poster by produceState<Bitmap?>(null, owner, reference) {
        value = null
        val user = owner ?: return@produceState
        if (!MobsterCommunityMedia.isReference(reference)) return@produceState
        try {
            // Reauthorize every newly mounted card before using an in-memory frame.
            val grant = MobsterCommunityMedia.grant(user, reference.substringAfterLast('/'), "/assets/" in reference)
            if (grant.optString("mediaType") != "video") return@produceState
            val cacheKey = "$user:$reference"
            val frame = NativePosterMemory.get(cacheKey) ?: withContext(Dispatchers.IO) {
                NativePosterMemory.slots.withPermit {
                    NativePosterMemory.get(cacheKey) ?: run {
                        val reader = MediaMetadataRetriever()
                        val source = PosterSource(URL(grant.getString("url")))
                        try {
                            reader.setDataSource(source)
                            reader.getScaledFrameAtTime(500_000L, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, 640, 640)
                                ?: reader.getScaledFrameAtTime(0L, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, 640, 640)
                        } finally {
                            try { reader.release() } finally { source.close() }
                        }
                    }?.also { NativePosterMemory.put(cacheKey, it) }
                }
            }
            if (MobsterSession.accountId.value == user) value = frame
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { /* A source without usable range access retains the play affordance. */ }
    }
    return poster
}
