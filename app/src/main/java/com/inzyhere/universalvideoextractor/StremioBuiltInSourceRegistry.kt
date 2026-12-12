package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.CancellationException

/**
 * Mobster-owned source allowlist.
 *
 * Cinemeta and Anime Kitsu are metadata/catalogue-only. Neither is a media host.
 * Playback sources remain empty until a source passes Mobster's compatibility,
 * reliability and legal/security review. Users cannot add or edit entries.
 */
internal object StremioBuiltInSourceRegistry {
    val catalogueSources: List<StremioCatalogSource> = listOf(
        StremioCatalogSource(
            sourceKey = "cinemeta",
            manifestUrl = "https://v3-cinemeta.strem.io/manifest.json"
        ),
        // Referenced by CSX/CineStream for Kitsu anime metadata.
        // The live manifest declares catalog/meta/subtitles, but no stream resource.
        StremioCatalogSource(
            sourceKey = "kitsu-anime",
            manifestUrl = "https://anime-kitsu.strem.fun/manifest.json"
        )
    )

    val playbackSources: List<StremioCatalogSource> = emptyList()

    fun catalogueSource(sourceKey: String): StremioCatalogSource? =
        catalogueSources.firstOrNull { it.sourceKey == sourceKey }

    fun playbackSource(manifestUrl: String): StremioCatalogSource? =
        playbackSources.firstOrNull { it.manifestUrl == manifestUrl }
}

/** App-facing read-only access to Mobster-managed movie, series and anime catalogues. */
internal class StremioCatalogueDiscovery {
    private fun sourceForType(type: String): StremioCatalogSource = when (type) {
        "movie", "series" -> requireNotNull(StremioBuiltInSourceRegistry.catalogueSource("cinemeta"))
        "anime" -> requireNotNull(StremioBuiltInSourceRegistry.catalogueSource("kitsu-anime"))
        else -> throw IllegalArgumentException("Unsupported catalogue content type")
    }

    private fun repositoryForType(type: String) = StremioCatalogRepository(sourceForType(type))

    suspend fun availableCatalogues(): List<StremioAddonManifest.Catalog> {
        val result = mutableListOf<StremioAddonManifest.Catalog>()
        for (source in StremioBuiltInSourceRegistry.catalogueSources) {
            val supportedTypes = when (source.sourceKey) {
                "cinemeta" -> setOf("movie", "series")
                "kitsu-anime" -> setOf("anime")
                else -> emptySet()
            }
            val sourceCatalogues = try {
                StremioCatalogRepository(source).manifest().catalogs
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                emptyList()
            }
            result += sourceCatalogues.filter {
                it.type in supportedTypes && it.id.isNotBlank()
            }
        }
        return result
    }

    suspend fun browse(
        type: String,
        catalogId: String,
        extras: List<StremioCatalogApi.Extra> = emptyList()
    ): List<StremioCatalogApi.CatalogItem> {
        val repository = repositoryForType(type)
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
    ): StremioCatalogApi.Metadata? = repositoryForType(type).metadata(type, metaId)
}
