package com.inzyhere.universalvideoextractor

/**
 * Mobster-owned source allowlist.
 *
 * Cinemeta is metadata/catalogue-only: it is never treated as a media host.
 * Playback sources remain empty until a source passes Mobster's compatibility,
 * reliability and legal/security review. Users cannot add or edit entries.
 */
internal object StremioBuiltInSourceRegistry {
    val catalogueSources: List<StremioCatalogSource> = listOf(
        StremioCatalogSource(
            sourceKey = "cinemeta",
            manifestUrl = "https://v3-cinemeta.strem.io/manifest.json"
        )
    )

    val playbackSources: List<StremioCatalogSource> = emptyList()

    fun catalogueSource(sourceKey: String): StremioCatalogSource? =
        catalogueSources.firstOrNull { it.sourceKey == sourceKey }

    fun playbackSource(manifestUrl: String): StremioCatalogSource? =
        playbackSources.firstOrNull { it.manifestUrl == manifestUrl }
}

/** App-facing read-only access to Mobster's built-in movie and series catalogues. */
internal class StremioCatalogueDiscovery(
    private val source: StremioCatalogSource =
        requireNotNull(StremioBuiltInSourceRegistry.catalogueSource("cinemeta"))
) {
    private val repository by lazy { StremioCatalogRepository(source) }

    suspend fun availableCatalogues(): List<StremioAddonManifest.Catalog> =
        repository.manifest().catalogs.filter { catalog ->
            (catalog.type == "movie" || catalog.type == "series") &&
                catalog.id.isNotBlank()
        }

    suspend fun browse(
        type: String,
        catalogId: String,
        extras: List<StremioCatalogApi.Extra> = emptyList()
    ): List<StremioCatalogApi.CatalogItem> {
        val manifest = repository.manifest()
        require(manifest.catalogs.any { it.type == type && it.id == catalogId }) {
            "Catalogue is not declared by the built-in source manifest"
        }
        return repository.catalog(type, catalogId, extras)
    }

    suspend fun search(
        type: String,
        query: String
    ): List<StremioCatalogApi.CatalogItem> {
        require(type == "movie" || type == "series") { "Unsupported catalogue content type" }
        val term = query.trim().take(160)
        require(term.isNotBlank()) { "Search query cannot be blank" }
        val searchableCatalog = availableCatalogues().firstOrNull {
            it.type == type && "search" in it.extra
        } ?: throw IllegalStateException("Built-in catalogue does not support search for this content type")
        return browse(
            type = type,
            catalogId = searchableCatalog.id,
            extras = listOf(StremioCatalogApi.Extra("search", term))
        )
    }

    suspend fun metadata(
        type: String,
        metaId: String
    ): StremioCatalogApi.Metadata? = repository.metadata(type, metaId)
}
