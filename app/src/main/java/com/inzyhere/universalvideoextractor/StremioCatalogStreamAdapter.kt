package com.inzyhere.universalvideoextractor

/**
 * Resolves protocol stream IDs through a source that is compiled into Mobster's
 * trusted registry. The lookup never accepts an arbitrary URL from a caller.
 */
internal fun interface StremioStreamLookup {
    suspend fun findStreams(context: CatalogContentContext): List<StremioCatalogApi.Stream>?
}

internal class StremioCatalogStreamAdapter(
    private val lookup: StremioStreamLookup
) : MobsterExtractionEngine.ProviderAdapter {
    override val id: String = "stremio-catalog"
    override val priority: Int = -100

    override fun canHandle(uri: android.net.Uri): Boolean = false

    override suspend fun extract(
        request: MobsterExtractionEngine.Request
    ): MobsterExtractionEngine.Attempt {
        val context = request.contentContext
            ?.takeIf { it.isValid() }
            ?: return MobsterExtractionEngine.Attempt.Failure(
                "invalid_catalog_context",
                "Catalogue playback identity is invalid"
            )

        val streams = lookup.findStreams(context)
            ?: return MobsterExtractionEngine.Attempt.Failure(
                "catalog_source_unavailable",
                "This Mobster catalogue source is not currently available",
                retryable = true
            )
        val selected = streams.firstOrNull { stream ->
            stream.url?.let { MobsterExtractionEngine.isHttpUrl(it) } == true
        } ?: streams.firstOrNull { stream ->
            stream.externalUrl?.let { MobsterExtractionEngine.isHttpUrl(it) } == true
        } ?: return MobsterExtractionEngine.Attempt.Failure(
            "catalog_stream_unavailable",
            "No directly playable stream was returned for this title",
            retryable = true
        )

        val mediaUrl = selected.url ?: selected.externalUrl.orEmpty()
        val path = runCatching { android.net.Uri.parse(mediaUrl).lastPathSegment.orEmpty() }
            .getOrDefault("")
        val mime = when {
            path.endsWith(".m3u8", true) -> "application/x-mpegURL"
            path.endsWith(".mpd", true) -> "application/dash+xml"
            path.endsWith(".mp4", true) -> "video/mp4"
            path.endsWith(".webm", true) -> "video/webm"
            else -> null
        }
        val delivery = when {
            mime == "application/x-mpegURL" -> MobsterExtractionEngine.DeliveryType.HLS
            mime == "application/dash+xml" -> MobsterExtractionEngine.DeliveryType.DASH
            else -> MobsterExtractionEngine.DeliveryType.PROGRESSIVE
        }
        val descriptor = MobsterExtractionEngine.Descriptor(
            providerId = id,
            sourcePageUrl = request.sourceUrl.ifBlank { context.addonManifestUrl },
            mediaUrl = mediaUrl,
            mimeType = mime,
            deliveryType = delivery,
            title = selected.title ?: selected.name.orEmpty(),
            providerPayload = org.json.JSONObject()
                .put("ok", true)
                .put("url", mediaUrl)
                .put("mime_type", mime.orEmpty())
                .put("title", selected.title ?: selected.name.orEmpty())
                .put("mode", if (delivery == MobsterExtractionEngine.DeliveryType.HLS ||
                    delivery == MobsterExtractionEngine.DeliveryType.DASH) "manifest" else "direct")
                .put("resolution_path", "stremio_catalog")
                .put("provider_id", id)
                .toString()
        )
        return if (descriptor.isPlayable()) {
            MobsterExtractionEngine.Attempt.Success(descriptor)
        } else {
            MobsterExtractionEngine.Attempt.Failure(
                "invalid_catalog_stream",
                "The catalogue source returned an invalid playback URL",
                retryable = true
            )
        }
    }
}

/**
 * Only entries compiled into this registry can be used for catalogue playback.
 * Keep empty until Mobster approves and ships a specific public source.
 */
internal object StremioManagedSourceRegistry : StremioStreamLookup {
    private val sources: List<StremioCatalogSource> = emptyList()

    override suspend fun findStreams(
        context: CatalogContentContext
    ): List<StremioCatalogApi.Stream>? {
        if (!context.isValid()) return null
        val source = sources.firstOrNull {
            it.manifestUrl.equals(context.addonManifestUrl, ignoreCase = false)
        } ?: return null
        return StremioCatalogRepository(source).streams(
            type = context.contentType,
            streamVideoId = context.streamVideoId
        )
    }
}
