package com.inzyhere.universalvideoextractor

import android.net.Uri
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withTimeout
import java.util.concurrent.ConcurrentHashMap

/** Provider-neutral contracts; adapters must use permitted public access paths. */
internal object MobsterExtractionEngine {
    enum class DeliveryType { PROGRESSIVE, HLS, DASH, SEPARATE_TRACKS, UNKNOWN }

    data class Request(
        val sourceUrl: String,
        val headers: Map<String, String> = emptyMap(),
        val forceRefresh: Boolean = false
    )

    data class Descriptor(
        val providerId: String,
        val sourcePageUrl: String,
        val mediaUrl: String = "",
        val videoUrl: String = "",
        val audioUrl: String = "",
        val mimeType: String? = null,
        val deliveryType: DeliveryType = DeliveryType.UNKNOWN,
        val headers: Map<String, String> = emptyMap(),
        val title: String = "",
        val expiresAtEpochMs: Long? = null,
        /** Original provider payload preserves captions, descriptions and provider metadata. */
        val providerPayload: String = ""
    ) {
        fun isPlayable(): Boolean = when (deliveryType) {
            DeliveryType.SEPARATE_TRACKS -> isHttpUrl(videoUrl) && isHttpUrl(audioUrl)
            else -> isHttpUrl(mediaUrl)
        }
    }

    sealed interface Attempt {
        data class Success(val descriptor: Descriptor) : Attempt
        data class Unsupported(val reason: String = "Provider is not supported") : Attempt
        data class Failure(
            val code: String,
            val message: String,
            val retryable: Boolean = false
        ) : Attempt
    }

    interface ProviderAdapter {
        val id: String
        val priority: Int get() = 100
        fun canHandle(uri: Uri): Boolean
        suspend fun extract(request: Request): Attempt
    }

    class ProviderRegistry(adapters: List<ProviderAdapter> = emptyList()) {
        private val lock = Any()
        private val registered = LinkedHashMap<String, ProviderAdapter>()

        init { adapters.forEach(::register) }

        fun register(adapter: ProviderAdapter) = synchronized(lock) {
            require(adapter.id.isNotBlank()) { "Provider id cannot be blank" }
            require(!registered.containsKey(adapter.id)) {
                "Provider adapter already registered: " + adapter.id
            }
            registered[adapter.id] = adapter
        }

        fun adaptersFor(uri: Uri): List<ProviderAdapter> = synchronized(lock) {
            registered.values
                .filter { runCatching { it.canHandle(uri) }.getOrDefault(false) }
                .sortedBy { it.priority }
        }

        fun providerIdFor(rawUrl: String): String {
            val uri = parsePublicUri(rawUrl) ?: return "invalid"
            return adaptersFor(uri).firstOrNull()?.id ?: "generic"
        }
    }

    /** Direct media URLs bypass page extraction entirely. */
    class DirectMediaAdapter : ProviderAdapter {
        override val id = "direct"
        override val priority = 0
        private val extensions = setOf("mp4", "m4v", "webm", "mov", "mkv", "m3u8", "mpd")

        override fun canHandle(uri: Uri): Boolean =
            uri.lastPathSegment?.substringAfterLast('.', "")?.lowercase() in extensions

        override suspend fun extract(request: Request): Attempt {
            val uri = parsePublicUri(request.sourceUrl)
                ?: return Attempt.Failure("invalid_url", "Only public HTTP(S) URLs are supported")
            if (!canHandle(uri)) return Attempt.Unsupported()
            val extension = uri.lastPathSegment.orEmpty()
                .substringAfterLast('.', "").lowercase()
            val type = when (extension) {
                "m3u8" -> DeliveryType.HLS
                "mpd" -> DeliveryType.DASH
                else -> DeliveryType.PROGRESSIVE
            }
            val mime = when (type) {
                DeliveryType.HLS -> "application/x-mpegURL"
                DeliveryType.DASH -> "application/dash+xml"
                else -> when (extension) {
                    "mp4", "m4v" -> "video/mp4"
                    "webm" -> "video/webm"
                    "mov" -> "video/quicktime"
                    "mkv" -> "video/x-matroska"
                    else -> null
                }
            }
            return Attempt.Success(
                Descriptor(
                    providerId = id,
                    sourcePageUrl = request.sourceUrl,
                    mediaUrl = request.sourceUrl,
                    mimeType = mime,
                    deliveryType = type,
                    headers = request.headers
                )
            )
        }
    }

    /** Keeps the existing yt-dlp bridge behind the same adapter contract. */
    class YtDlpFallbackAdapter(
        private val resolver: suspend (Request) -> Attempt
    ) : ProviderAdapter {
        override val id = "yt-dlp"
        override val priority = Int.MAX_VALUE
        override fun canHandle(uri: Uri): Boolean = true
        override suspend fun extract(request: Request): Attempt = resolver(request)
    }

    class Engine(
        val registry: ProviderRegistry,
        maxConcurrentExtractions: Int = 3,
        private val adapterTimeoutMs: Long = 12_000L
    ) {
        private val permits = Semaphore(maxConcurrentExtractions.coerceAtLeast(1))
        private val providerFailures = ConcurrentHashMap<String, FailureState>()

        init { require(adapterTimeoutMs > 0L) }

        suspend fun resolve(request: Request): Attempt {
            val uri = parsePublicUri(request.sourceUrl)
                ?: return Attempt.Failure(
                    "invalid_url",
                    "Only public HTTP(S) media pages and direct media URLs are supported"
                )
            val candidates = registry.adaptersFor(uri)
            if (candidates.isEmpty()) return Attempt.Unsupported("No adapter registered")

            return permits.withPermit {
                var lastFailure: Attempt.Failure? = null
                for (adapter in candidates) {
                    if (isCoolingDown(adapter.id)) continue
                    val result = try {
                        withTimeout(adapterTimeoutMs) { adapter.extract(request) }
                    } catch (cancelled: CancellationException) {
                        if (cancelled !is TimeoutCancellationException) throw cancelled
                        Attempt.Failure("provider_timeout", adapter.id + " timed out", true)
                    } catch (error: Exception) {
                        Attempt.Failure(
                            "provider_error",
                            error.message?.take(240) ?: "Provider extraction failed",
                            true
                        )
                    }
                    when (result) {
                        is Attempt.Success -> {
                            if (!result.descriptor.isPlayable()) {
                                recordFailure(adapter.id)
                                lastFailure = Attempt.Failure(
                                    "invalid_descriptor",
                                    "Provider returned no valid playable HTTP(S) media URL"
                                )
                                continue
                            }
                            providerFailures.remove(adapter.id)
                            return@withPermit result
                        }
                        is Attempt.Unsupported -> Unit
                        is Attempt.Failure -> {
                            recordFailure(adapter.id)
                            lastFailure = result
                        }
                    }
                }
                lastFailure ?: Attempt.Unsupported("No adapter could resolve this source")
            }
        }

        private fun isCoolingDown(id: String): Boolean =
            (providerFailures[id]?.openUntilNanos ?: 0L) > System.nanoTime()

        private fun recordFailure(id: String) {
            providerFailures.compute(id) { _, previous ->
                val failures = (previous?.failures ?: 0) + 1
                val cooldownSeconds = if (failures < 3) 0L else
                    (15L * (1L shl (failures - 3).coerceAtMost(4))).coerceAtMost(240L)
                FailureState(
                    failures,
                    System.nanoTime() + cooldownSeconds * 1_000_000_000L
                )
            }
        }

        private data class FailureState(val failures: Int, val openUntilNanos: Long)
    }

    fun defaultRegistry(resolver: suspend (Request) -> Attempt): ProviderRegistry =
        ProviderRegistry(listOf(DirectMediaAdapter(), YtDlpFallbackAdapter(resolver)))

    fun isHttpUrl(raw: String): Boolean = parsePublicUri(raw) != null

    private fun parsePublicUri(raw: String): Uri? {
        val uri = runCatching { Uri.parse(raw.trim()) }.getOrNull() ?: return null
        val scheme = uri.scheme?.lowercase()
        if (scheme != "http" && scheme != "https") return null
        if (uri.host.isNullOrBlank() || !uri.userInfo.isNullOrBlank()) return null
        return uri
    }
}
