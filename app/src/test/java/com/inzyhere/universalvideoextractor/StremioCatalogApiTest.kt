package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class StremioCatalogApiTest {
    private val manifestUrl = "https://catalog.example.org/manifest.json"

    @Test fun buildsCatalogueAndMetadataPaths() {
        assertEquals(
            "https://catalog.example.org/catalog/movie/top.json",
            StremioCatalogApi.catalogUrl(manifestUrl, "movie", "top")
        )
        assertEquals(
            "https://catalog.example.org/meta/series/show.id.json",
            StremioCatalogApi.metadataUrl(manifestUrl, "series", "show.id")
        )
    }

    @Test fun buildsAnimeCatalogueAndMetadataPaths() {
        assertEquals(
            "https://catalog.example.org/catalog/anime/kitsu-anime-trending.json",
            StremioCatalogApi.catalogUrl(manifestUrl, "anime", "kitsu-anime-trending")
        )
        assertEquals(
            "https://catalog.example.org/meta/anime/kitsu%3A123.json",
            StremioCatalogApi.metadataUrl(manifestUrl, "anime", "kitsu:123")
        )
    }

    @Test fun buildsStreamPathFromProtocolVideoId() {
        assertEquals(
            "https://catalog.example.org/stream/series/show%3A2%3A4.json",
            StremioCatalogApi.streamsUrl(manifestUrl, "series", "show:2:4")
        )
    }

    @Test fun encodesExtraFiltersWithoutDoubleEncoding() {
        assertEquals(
            "https://catalog.example.org/catalog/movie/search/search=Spider%20Man&skip=20.json",
            StremioCatalogApi.catalogUrl(
                manifestUrl,
                "movie",
                "search",
                listOf(
                    StremioCatalogApi.Extra("search", "Spider Man"),
                    StremioCatalogApi.Extra("skip", "20")
                )
            )
        )
    }

    @Test fun rejectsUnsafeTypesIdsAndExtraParameters() {
        assertThrows(IllegalArgumentException::class.java) {
            StremioCatalogApi.catalogUrl(manifestUrl, "live", "top")
        }
        assertThrows(IllegalArgumentException::class.java) {
            StremioCatalogApi.metadataUrl(manifestUrl, "movie", "../private")
        }
        assertThrows(IllegalArgumentException::class.java) {
            StremioCatalogApi.catalogUrl(
                manifestUrl, "movie", "search",
                listOf(StremioCatalogApi.Extra("search&admin", "x"))
            )
        }
    }
}
