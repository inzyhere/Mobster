package com.inzyhere.universalvideoextractor

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import java.io.ByteArrayOutputStream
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
internal class PosterSource(private val url: URL, budgetMs: Long = 20_000L,
                            maxRequests: Int = POSTER_MAX_REQUESTS) : MediaDataSource() {
    private var length = -1L
    private var remaining = maxRequests
    private val deadline = SystemClock.elapsedRealtime() + budgetMs
    private var closed = false
    private val blocks = object : LinkedHashMap<Long, ByteArray>(4, .75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<Long, ByteArray>?): Boolean = size > 4
    }

    private fun fetch(offset: Long): ByteArray {
        check(!closed && remaining-- > 0 && SystemClock.elapsedRealtime() < deadline)
        check(url.protocol == "https" && url.userInfo == null && url.ref == null &&
            url.host.isNotBlank() && url.port in setOf(-1, 443))
        val end = if (length > 0L) minOf(length - 1L, offset + POSTER_BLOCK_BYTES - 1L)
            else offset + POSTER_BLOCK_BYTES - 1L
        val http = url.openConnection() as HttpsURLConnection
        try {
            http.instanceFollowRedirects = false
            val remainingMs = (deadline - SystemClock.elapsedRealtime()).coerceIn(1L, 5_000L).toInt()
            http.connectTimeout = remainingMs
            http.readTimeout = remainingMs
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
                http.inputStream.use { input ->
                    var read = 0
                    while (read < bytes.size) {
                        check(SystemClock.elapsedRealtime() < deadline)
                        val count = input.read(bytes, read, bytes.size - read)
                        check(count > 0)
                        read += count
                    }
                }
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

/** Read only a bounded JPEG from an authorized, short-lived derivative grant. */
private fun fetchNativePoster(raw: String): Bitmap? {
    val url = URL(raw)
    check(url.protocol == "https" && url.userInfo == null && url.ref == null &&
        url.host.isNotBlank() && url.port in setOf(-1, 443))
    val http = url.openConnection() as HttpsURLConnection
    try {
        http.instanceFollowRedirects = false
        http.connectTimeout = 5000
        http.readTimeout = 5000
        http.setRequestProperty("Accept-Encoding", "identity")
        check(http.responseCode == 200)
        check(http.contentType?.substringBefore(';')?.trim()?.lowercase() == "image/jpeg")
        val max = 256 * 1024
        check(http.contentLengthLong in -1L..max.toLong())
        val output = ByteArrayOutputStream()
        http.inputStream.use { input ->
            val buffer = ByteArray(8192)
            while (true) {
                val n = input.read(buffer)
                if (n < 0) break
                check(n > 0 && output.size() + n <= max)
                output.write(buffer, 0, n)
            }
        }
        val bytes = output.toByteArray()
        val options = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options)
        check(options.outMimeType == "image/jpeg" &&
            options.outWidth in 1..640 && options.outHeight in 1..640)
        return BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
    } finally { http.disconnect() }
}

private object NativePosterMemory {
    data class Entry(val frame: Bitmap, val expiresAt: Long)
    private val cache = object : LruCache<String, Entry>(8 * 1024 * 1024) {
        override fun sizeOf(key: String, value: Entry): Int = value.frame.allocationByteCount
    }
    private val metadata = LruCache<String, Pair<PlaybackVideoMetadata, Long>>(128)
    val slots = Semaphore(2)
    fun metadata(key: String): PlaybackVideoMetadata? =
        metadata.get(key)?.takeIf { it.second > SystemClock.elapsedRealtime() }?.first
    fun putMetadata(key: String, value: PlaybackVideoMetadata) {
        metadata.put(key, value to (SystemClock.elapsedRealtime() + 60_000L))
    }
    fun get(key: String): Bitmap? = cache.get(key)?.takeIf { it.expiresAt > SystemClock.elapsedRealtime() }?.frame
    fun put(key: String, frame: Bitmap) {
        cache.put(key, Entry(frame, SystemClock.elapsedRealtime() + 60_000L))
    }
}

/** Metadata comes only from a previous authorized video read, never a poster aspect ratio. */
internal fun cachedNativePlaybackMetadata(owner: String, reference: String): PlaybackVideoMetadata? =
    NativePosterMemory.metadata("$owner:${MobsterSession.sessionGeneration.value}:$reference")
        .takeIf { MobsterSession.accountId.value == owner }

internal fun cacheNativePlaybackMetadata(owner: String, generation: Long, reference: String, value: PlaybackVideoMetadata) {
    if (MobsterSession.accountId.value == owner && MobsterSession.sessionGeneration.value == generation)
        NativePosterMemory.putMetadata("$owner:$generation:$reference", value)
}

@Composable
internal fun nativePoster(reference: String, audioOnly: Boolean = false, position: Int = 0,
                          expectedAttachment: String? = null): Bitmap? {
    val owner by MobsterSession.accountId.collectAsState()
    val generation by MobsterSession.sessionGeneration.collectAsState()
    return key(owner, generation, reference, audioOnly, position, expectedAttachment) {
        val poster by produceState<Bitmap?>(null, owner, generation, reference, audioOnly, position, expectedAttachment) {
            value = null
            val user = owner ?: return@produceState
            val accountGeneration = generation
            if (!MobsterCommunityMedia.isReference(reference)) return@produceState
            try {
                // Reuse only a bounded, session-scoped preview authorization.
                val asset = "/assets/" in reference
                val grant = MobsterCommunityMedia.previewGrant(user, reference.substringAfterLast('/'),
                    asset, includeThumbnail = true, position = position)
                val attachment = grant.optString(if (asset) "assetId" else "attachmentContentId")
                if (expectedAttachment != null && attachment != expectedAttachment) return@produceState
                val kind = grant.optString("mediaType")
                if (kind != "audio" && !nativePosterCanReadMedia(kind, audioOnly)) return@produceState
                // A missing or withdrawn audio cover must not use a stale cached frame.
                if (kind == "audio" && grant.optString("thumbnailUrl").let { it.isBlank() || it == "null" }) return@produceState
                // A gallery page may carry a different asset than its parent/cover.
                // Include the exact position, authorized asset, and rendition URL path.
                // Never cache the signature or infer a frame from a different attachment.
                val cacheKey = if (audioOnly) "$user:$accountGeneration:$reference" else
                    "$user:$accountGeneration:$reference:$position:$attachment:" +
                    grant.optString("url").substringBefore('?') + ":" +
                    grant.optString("thumbnailUrl").substringBefore('?')
                val frame = NativePosterMemory.get(cacheKey) ?: withContext(Dispatchers.IO) {
                    NativePosterMemory.slots.withPermit {
                        NativePosterMemory.get(cacheKey) ?: run {
                            val thumbnail = grant.optString("thumbnailUrl").takeIf {
                                it.isNotBlank() && it != "null"
                            }
                            val serverFrame = thumbnail?.let {
                                try { fetchNativePoster(it) }
                                catch (cancelled: CancellationException) { throw cancelled }
                                catch (_: Exception) { null }
                            }
                            if (serverFrame != null) return@run serverFrame
                            // Do not fetch or decode audio bytes to infer cover artwork.
                            if (!nativePosterCanReadMedia(kind, audioOnly)) return@run null
                            val reader = MediaMetadataRetriever()
                            val source = PosterSource(URL(grant.getString("url")))
                            try {
                                reader.setDataSource(source)
                                runCatching { readPlaybackVideoMetadata(reader) }.getOrNull()?.let {
                                    cacheNativePlaybackMetadata(user, accountGeneration, reference, it)
                                }
                                reader.getScaledFrameAtTime(500_000L, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, 640, 640)
                                    ?: reader.getScaledFrameAtTime(0L, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, 640, 640)
                            } finally {
                                try { reader.release() } finally { source.close() }
                            }
                        }?.also { NativePosterMemory.put(cacheKey, it) }
                    }
                }
                if (MobsterSession.accountId.value == user && MobsterSession.sessionGeneration.value == accountGeneration) value = frame
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { /* A source without usable range access retains the play affordance. */ }
        }
        poster
    }
}

/** Only the current authenticated viewer can renew native artwork. Keep the
 * decoded image in memory, not the signed grant in playback/history metadata. */
@Composable
internal fun musicArtworkModel(media: String, fallback: String): Any? {
    val owner by MobsterSession.accountId.collectAsState()
    val reference = nativeMusicCoverReference(media, BuildConfig.MOBSTER_ACCOUNT_API_URL)
    return if (reference != null && owner != null) nativePoster(reference, audioOnly = true)
    else fallback.takeIf { it.isNotBlank() }
}
