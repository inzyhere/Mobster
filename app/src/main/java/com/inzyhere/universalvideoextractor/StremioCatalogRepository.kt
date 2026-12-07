package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * A source descriptor supplied by Mobster's app-maintained registry.
 *
 * No settings screen, deep link, import intent or public API accepts a source URL.
 * Registry entries are shipped/updated by Mobster, not installed by end users.
 */
internal data class StremioCatalogSource(
    val sourceKey: String,
    val manifestUrl: String
) {
    init {
        require(sourceKey.matches(Regex("[a-z0-9][a-z0-9._-]{0,63}")))
        require(StremioAddonNetworkPolicy.isAllowedHttpsUrl(manifestUrl))
    }
}

/** Fetches catalogue, metadata and stream resources for a Mobster-managed source. */
internal class StremioCatalogRepository(
    private val source: StremioCatalogSource,
    private val transport: StremioAddonManifestTransport = StremioAddonManifestTransport()
) {
    suspend fun manifest(): StremioAddonManifest = withContext(Dispatchers.IO) {
        transport.fetchAndParse(source.manifestUrl)
            .takeIf { it.canResolveCatalogueContent() }
            ?: throw IllegalStateException("Managed source does not support catalogue metadata")
    }

    suspend fun catalog(
        type: String,
        catalogId: String,
        extras: List<StremioCatalogApi.Extra> = emptyList()
    ): List<StremioCatalogApi.CatalogItem> = withContext(Dispatchers.IO) {
        val url = StremioCatalogApi.catalogUrl(source.manifestUrl, type, catalogId, extras)
        StremioCatalogApi.parseCatalog(transport.fetchManifest(url), type)
    }

    suspend fun metadata(
        type: String,
        metaId: String
    ): StremioCatalogApi.Metadata? = withContext(Dispatchers.IO) {
        val url = StremioCatalogApi.metadataUrl(source.manifestUrl, type, metaId)
        StremioCatalogApi.parseMetadata(transport.fetchManifest(url), type, metaId)
    }

    /**
     * streamVideoId must be the exact ID returned by the selected metadata item's
     * videos array. For series this is commonly episode-specific; never synthesize it.
     */
    suspend fun streams(
        type: String,
        streamVideoId: String
    ): List<StremioCatalogApi.Stream> = withContext(Dispatchers.IO) {
        val url = StremioCatalogApi.streamsUrl(source.manifestUrl, type, streamVideoId)
        StremioCatalogApi.parseStreams(transport.fetchManifest(url))
    }
}
