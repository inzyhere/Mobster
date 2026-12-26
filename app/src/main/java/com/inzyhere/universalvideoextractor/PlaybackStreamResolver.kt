package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import android.os.SystemClock
import android.util.Log
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.security.MessageDigest
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.LinkedHashMap

/**
 * Short-lived cache for resolved playback URLs.
 *
 * Extractor calls are expensive and signed CDN URLs are temporary. Keep a small
 * in-memory cache so Home prewarming, Shorts paging and the full player can share
 * a recent resolution without persisting source cookies or signed URLs to disk.
 * Concurrent requests for the same page+headers are coalesced into one extraction.
 */
internal object PlaybackStreamResolver {
    private data class Entry(val payload: String, val expiresAtMs: Long)

    private const val DEFAULT_TTL_MS = 45_000L
    private const val MAX_ENTRIES = 64
    private const val MAX_EXPLICIT_TTL_MS = 180_000L
    private const val MAX_LOCKS = 64
    private const val SIGNED_URL_SAFETY_MS = 5_000L
    private val lock = Any()
    private val entries = object : LinkedHashMap<String, Entry>(MAX_ENTRIES, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, Entry>?): Boolean =
            size > MAX_ENTRIES
    }
    private data class KeyLockEntry(val mutex: Mutex, var users: Int = 0)
    private val keyLocks = object : LinkedHashMap<String, KeyLockEntry>(MAX_LOCKS, 0.75f, true) {}

    /**
     * The extraction engine owns resolution order. Direct media and supported
     * provider-native public APIs run first; the yt-dlp bridge is the bounded final
     * fallback and does not add credentials or bypass access restrictions.
     */
    private val extractionEngine by lazy(LazyThreadSafetyMode.SYNCHRONIZED) {
        MobsterExtractionEngine.Engine(
            MobsterExtractionEngine.defaultRegistry { request ->
                val appContext = requireNotNull(appContextForExtraction) {
                    "Playback extraction context was not initialized"
                }
                ensureVidzapPython(appContext)
                // Resolve Shorts, shared and embedded links as a single video.
                // Keep the original URL as the queue key and playback identity.
                val source = MobsterPlaybackRouter.youtubeVideoId(request.sourceUrl)
                    ?.let { "https://www.youtube.com/watch?v=$it" } ?: request.sourceUrl
                val rawHeaders = JSONObject(request.headers)
                val payload = Python.getInstance().getModule("feed_bridge").callAttr(
                    "resolve_playback_url",
                    source,
                    appContext.applicationInfo.nativeLibraryDir + "/libqjs.so",
                    rawHeaders.toString(),
                    request.preferredVideoCodec.orEmpty(),
                    request.maxVideoHeight ?: 0,
                    request.audioOnly
                ).toString()
                // Blocking adapters may finish after their calling surface was cancelled.
                // Do not publish or cache that result on behalf of a cancelled request.
                currentCoroutineContext().ensureActive()
                val json = runCatching { JSONObject(payload) }.getOrNull()
                    ?: return@defaultRegistry MobsterExtractionEngine.Attempt.Failure(
                        "invalid_provider_response", "The provider returned invalid extraction data"
                    )
                if (!json.optBoolean("ok")) {
                    return@defaultRegistry MobsterExtractionEngine.Attempt.Failure(
                        json.optString("error_code", "extraction_failed"),
                        json.optString("error", "The provider could not resolve this media"),
                        retryable = json.optBoolean("retryable", false)
                    )
                }
                val mediaUrl = json.optString("url")
                val videoUrl = json.optString("video_url")
                val audioUrl = json.optString("audio_url")
                val mime = json.optString("mime_type").takeIf { it.isNotBlank() }
                val delivery = when {
                    videoUrl.startsWith("https://") || videoUrl.startsWith("http://") ->
                        MobsterExtractionEngine.DeliveryType.SEPARATE_TRACKS
                    mime?.contains("mpegurl", true) == true ->
                        MobsterExtractionEngine.DeliveryType.HLS
                    mime?.contains("dash", true) == true ->
                        MobsterExtractionEngine.DeliveryType.DASH
                    else -> MobsterExtractionEngine.DeliveryType.PROGRESSIVE
                }
                MobsterExtractionEngine.Attempt.Success(
                    MobsterExtractionEngine.Descriptor(
                        providerId = "yt-dlp",
                        sourcePageUrl = request.sourceUrl,
                        mediaUrl = mediaUrl,
                        videoUrl = videoUrl,
                        audioUrl = audioUrl,
                        mimeType = mime,
                        deliveryType = delivery,
                        title = json.optString("title"),
                        providerPayload = payload
                    )
                )
            },
            catalogStreamAdapter = StremioCatalogStreamAdapter(StremioManagedSourceRegistry)
        )
    }

    // Set immediately before the engine is first used; kept separate from the
    // calling Activity so the singleton never retains an Activity context.
    @Volatile private var appContextForExtraction: Context? = null

    private fun canonicalHeaders(raw: String): String {
        val json = runCatching { JSONObject(raw) }.getOrDefault(JSONObject())
        return JSONObject().apply {
            json.keys().asSequence().toList().sorted().forEach { name -> put(name, json.optString(name)) }
        }.toString()
    }

    private fun keyFor(
        pageUrl: String,
        headersJson: String,
        preferredVideoCodec: String? = null,
        maxVideoHeight: Int? = null,
        contentContext: CatalogContentContext? = null,
        audioOnly: Boolean = false
    ): String {
        val digest = MessageDigest.getInstance("SHA-256")
            .digest((pageUrl + "\u0000" + canonicalHeaders(headersJson) + "\u0000" +
                preferredVideoCodec.orEmpty() + "\u0000" + (maxVideoHeight ?: 0) + "\u0000" +
                contentContext?.toJsonString().orEmpty() + "\u0000" + audioOnly).toByteArray(Charsets.UTF_8))
        return digest.joinToString("") { "%02x".format(it) }
    }

    /**
     * Reserve a keyed mutex before returning it. Without the user count, an
     * unlocked mutex can be evicted after a caller obtains it but before that
     * caller reaches withLock(), allowing a second mutex for the same key and
     * duplicate concurrent extraction.
     */
    private fun mutexFor(key: String): KeyLockEntry = synchronized(lock) {
        val entry = keyLocks[key] ?: KeyLockEntry(Mutex()).also { keyLocks[key] = it }
        entry.users += 1
        trimKeyLocksLocked()
        entry
    }

    private fun releaseMutex(key: String, entry: KeyLockEntry) = synchronized(lock) {
        if (keyLocks[key] === entry) {
            entry.users = (entry.users - 1).coerceAtLeast(0)
        }
        trimKeyLocksLocked()
    }

    private fun trimKeyLocksLocked() {
        if (keyLocks.size <= MAX_LOCKS) return
        val iterator = keyLocks.entries.iterator()
        while (keyLocks.size > MAX_LOCKS && iterator.hasNext()) {
            val entry = iterator.next()
            if (entry.value.users == 0 && !entry.value.mutex.isLocked) iterator.remove()
        }
    }

    internal fun cacheTtlMs(payload: JSONObject, nowEpochMs: Long): Long {
        val urls = listOf(
            payload.optString("url"),
            payload.optString("stream_url"),
            payload.optString("video_url"),
            payload.optString("audio_url")
        ).filter { it.startsWith("https://") || it.startsWith("http://") }
        val expiries = urls.mapNotNull { raw ->
            runCatching {
                val uri = Uri.parse(raw)
                val queryNames = uri.queryParameterNames.associateBy { it.lowercase() }
                fun parameter(name: String) = queryNames[name.lowercase()]?.let(uri::getQueryParameter)
                val absolute = listOf("expire", "expires", "exp")
                    .firstNotNullOfOrNull { parameter(it)?.toLongOrNull() }
                if (absolute != null) {
                    // Providers use either epoch seconds or epoch milliseconds.
                    if (absolute > 10_000_000_000L) absolute / 1_000L else absolute
                } else {
                    val signedAt = parameter("x-amz-date") ?: parameter("x-goog-date")
                    val lifetimeSeconds = parameter("x-amz-expires")?.toLongOrNull()
                        ?: parameter("x-goog-expires")?.toLongOrNull()
                    if (signedAt != null && lifetimeSeconds != null) {
                        val formatter = DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmmss'Z'")
                        val signedInstant = formatter.parse(signedAt).let {
                            java.time.LocalDateTime.from(it).toInstant(ZoneOffset.UTC)
                        }
                        signedInstant.epochSecond + lifetimeSeconds
                    } else null
                }
            }.getOrNull()
        }
        val descriptorExpiryMs = payload.optLong("expires_at_epoch_ms", 0L)
            .takeIf { it > 0L }
        val allExpiries = expiries + listOfNotNull(descriptorExpiryMs?.div(1_000L))
        if (allExpiries.isEmpty()) return DEFAULT_TTL_MS
        val remaining = allExpiries.minOrNull()!! * 1_000L - nowEpochMs - SIGNED_URL_SAFETY_MS
        return minOf(MAX_EXPLICIT_TTL_MS, remaining).coerceAtLeast(0L)
    }

    suspend fun resolve(
        context: Context,
        pageUrl: String,
        headersJson: String,
        forceRefresh: Boolean = false,
        preferredVideoCodec: String? = null,
        maxVideoHeight: Int? = null,
        contentContext: CatalogContentContext? = null,
        audioOnly: Boolean = false
    ): String = withContext(Dispatchers.IO) {
        if (NativePlaybackAccess.requiresAuthorizedStream(pageUrl)) {
            return@withContext JSONObject().put("ok", false)
                .put("error_code", NativePlaybackAccess.ERROR_CODE)
                .put("error", NativePlaybackAccess.MESSAGE)
                .put("retryable", false).toString()
        }
        // Native media has a stable account API identity. Never pass it to external
        // extractors or cache a signed grant across accounts.
        if (MobsterCommunityMedia.isReference(pageUrl)) {
            return@withContext MobsterCommunityMedia.resolvePlayback(pageUrl,
                if (audioOnly) 0 else null)
        }
        // A catalogue identity must be resolved from its exact Stremio stream ID;
        // never let a direct-media shortcut or provider router bypass that identity.
        if (contentContext == null) {
            when (val route = MobsterPlaybackRouter.route(pageUrl)) {
                MobsterPlaybackRouter.Route.Invalid ->
                    return@withContext JSONObject().put("ok", false)
                        .put("error_code", "invalid_source_url")
                        .put("error", "This source URL is not a supported public HTTP(S) address.").toString()
                is MobsterPlaybackRouter.Route.NativeMedia -> {
                    Log.d("MobsterPlaybackMetrics", "source_route=native delivery=${route.delivery}")
                    val safeHeaders = MediaRequestHeaders.sanitizeJson(headersJson, pageUrl)
                    val headerObject = runCatching { JSONObject(safeHeaders) }.getOrDefault(JSONObject())
                    val result = JSONObject().put("ok", true).put("url", pageUrl)
                        .put("mime_type", route.mimeType.orEmpty()).put("http_headers", headerObject)
                    if (audioOnly && route.mimeType?.startsWith("audio/") == true) {
                        result.put("audio_url", pageUrl).put("audio_headers", headerObject)
                    }
                    return@withContext result.toString()
                }
                is MobsterPlaybackRouter.Route.ResolveProvider -> {
                    // Fail closed even if Android Uri and java.net.URI disagree on a provider URL.
                    if (route.providerId == "youtube") return@withContext JSONObject().put("ok", false)
                        .put("error_code", NativePlaybackAccess.ERROR_CODE)
                        .put("error", NativePlaybackAccess.MESSAGE).put("retryable", false).toString()
                    Log.d("MobsterPlaybackMetrics", "source_route=provider adapter=${route.providerId}")
                }
            }
        }
        // Playback extraction is intentionally public-media-only. Strip browser
        // cookies and non-allowlisted headers before cache-keying or provider calls.
        val safeHeadersJson = MediaRequestHeaders.sanitizeJson(headersJson, pageUrl)
        val key = keyFor(pageUrl, safeHeadersJson, preferredVideoCodec, maxVideoHeight, contentContext, audioOnly)
        // A forced caller may join a refresh already in flight, but must not
        // reuse the entry that was visible when this request began.
        val entryAtRequest = synchronized(lock) { entries[key] }
        val keyLockEntry = mutexFor(key)
        val keyMutex = keyLockEntry.mutex
        val wasInFlight = synchronized(lock) {
            keyLockEntry.users > 1 || keyMutex.isLocked
        }
        val lockWaitStartedAt = SystemClock.elapsedRealtime()
        try {
            keyMutex.withLock {
            val lockWaitMs = SystemClock.elapsedRealtime() - lockWaitStartedAt
            val now = SystemClock.elapsedRealtime()
            synchronized(lock) {
                entries[key]?.takeIf {
                    canReuseResolvedEntry(forceRefresh, it !== entryAtRequest, it.expiresAtMs, now)
                }?.let {
                    Log.d(
                        "MobsterPlaybackMetrics",
                        "resolver_cache_hit lock_wait_ms=$lockWaitMs inflight_deduplicated=$wasInFlight"
                    )
                    return@withLock it.payload
                }
                entries.remove(key)
            }

            val startedAt = SystemClock.elapsedRealtime()
            appContextForExtraction = context.applicationContext
            val requestHeaders = runCatching {
                val source = JSONObject(safeHeadersJson.ifBlank { "{}" })
                buildMap {
                    val keys = source.keys()
                    while (keys.hasNext()) {
                        val name = keys.next()
                        val value = source.optString(name)
                        if (value.isNotBlank()) put(name, value)
                    }
                }
            }.getOrDefault(emptyMap())
            val payload = when (val result = extractionEngine.resolve(
                MobsterExtractionEngine.Request(
                    sourceUrl = pageUrl,
                    headers = requestHeaders,
                    forceRefresh = forceRefresh,
                    preferredVideoCodec = preferredVideoCodec,
                    maxVideoHeight = maxVideoHeight,
                    contentContext = contentContext?.takeIf { it.isValid() },
                    audioOnly = audioOnly
                )
            )) {
                is MobsterExtractionEngine.Attempt.Success -> {
                    val descriptor = result.descriptor
                    descriptor.providerPayload.ifBlank {
                        val mode = when (descriptor.deliveryType) {
                            MobsterExtractionEngine.DeliveryType.HLS,
                            MobsterExtractionEngine.DeliveryType.DASH -> "manifest"
                            MobsterExtractionEngine.DeliveryType.SEPARATE_TRACKS -> "merged_tracks"
                            else -> "direct"
                        }
                        JSONObject()
                            .put("ok", true)
                            .put("url", descriptor.mediaUrl)
                            .put("video_url", descriptor.videoUrl)
                            .put("audio_url", descriptor.audioUrl)
                            .put("title", descriptor.title)
                            .put("mime_type", descriptor.mimeType ?: "")
                            .put("http_headers", JSONObject(descriptor.headers))
                            .put("mode", mode)
                            .put("resolution_path", "native_extraction_engine")
                            .put("provider_id", descriptor.providerId)
                            .put("expires_at_epoch_ms", descriptor.expiresAtEpochMs ?: 0L)
                            .toString()
                    }
                }
                is MobsterExtractionEngine.Attempt.Failure ->
                    JSONObject().put("ok", false).put("error", result.message)
                        .put("error_code", result.code)
                        .put("retryable", result.retryable).toString()
                is MobsterExtractionEngine.Attempt.Unsupported ->
                    JSONObject().put("ok", false).put("error", result.reason).toString()
            }

            val json = runCatching { JSONObject(payload) }.getOrNull()
            val hasPlayableUrl = json?.let { parsed ->
                parsed.optBoolean("ok") && (
                    parsed.optString("url").startsWith("https://") ||
                        parsed.optString("url").startsWith("http://") ||
                         (audioOnly && parsed.optString("audio_url").startsWith("https://")) ||
                        ((parsed.optString("video_url").startsWith("https://") ||
                            parsed.optString("video_url").startsWith("http://")) &&
                            (parsed.optString("audio_url").startsWith("https://") ||
                                parsed.optString("audio_url").startsWith("http://")))
                    )
            } == true
            var ttlMs = 0L
            if (hasPlayableUrl && json != null) {
                ttlMs = cacheTtlMs(json, System.currentTimeMillis())
                if (ttlMs > 0L) {
                    synchronized(lock) {
                        entries[key] = Entry(payload, SystemClock.elapsedRealtime() + ttlMs)
                    }
                }
            }
            val mode = json?.optString("mode").orEmpty()
            Log.d(
                "MobsterPlaybackMetrics",
                "resolver_ms=${SystemClock.elapsedRealtime() - startedAt} lock_wait_ms=$lockWaitMs " +
                    "success=$hasPlayableUrl mode=$mode cache_ttl_ms=$ttlMs inflight_deduplicated=$wasInFlight"
            )
            if (hasPlayableUrl && ttlMs == 0L) {
                // A just-resolved signed stream can already be unusable. Return
                // a recoverable failure rather than handing it to the decoder.
                JSONObject().put("ok", false)
                    .put("error_code", "expired_stream_url")
                    .put("error", "The resolved stream expired. Retry to refresh it.")
                    .put("retryable", true).toString()
            } else payload
            }
        } finally {
            releaseMutex(key, keyLockEntry)
        }
    }

    fun invalidate(pageUrl: String, headersJson: String, audioOnly: Boolean = false,
                   preferredVideoCodec: String? = null, maxVideoHeight: Int? = null,
                   contentContext: CatalogContentContext? = null) {
        val key = keyFor(pageUrl, MediaRequestHeaders.sanitizeJson(headersJson, pageUrl),
            preferredVideoCodec, maxVideoHeight, contentContext, audioOnly)
        synchronized(lock) { entries.remove(key) }
    }
}

/** A force refresh may reuse only a fresh replacement created after its request began. */
internal fun canReuseResolvedEntry(forceRefresh: Boolean, replacedSinceRequest: Boolean,
                                   expiresAtMs: Long, nowMs: Long): Boolean =
    expiresAtMs > nowMs && (!forceRefresh || replacedSinceRequest)
