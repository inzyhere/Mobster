package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], manifest = Config.NONE)
class StremioCatalogPlaybackRoutingTest {
    @Test fun catalogueIdentityUsesStremioAdapterBeforeGenericProviders() = runBlocking {
        val context = CatalogContentContext(
            addonManifestUrl = "https://catalog.example.org/manifest.json",
            metaId = "series.42",
            streamVideoId = "series.42:1:3",
            contentType = "series",
            season = 1,
            episode = 3
        )
        var lookedUpId: String? = null
        val adapter = StremioCatalogStreamAdapter { requested ->
            lookedUpId = requested.streamVideoId
            listOf(
                StremioCatalogApi.Stream(
                    name = "Mobster source",
                    title = "Episode 3",
                    url = "https://cdn.example.org/episode/3.mp4",
                    externalUrl = null
                )
            )
        }
        val engine = MobsterExtractionEngine.Engine(
            registry = MobsterExtractionEngine.ProviderRegistry(),
            catalogStreamAdapter = adapter
        )

        val result = engine.resolve(
            MobsterExtractionEngine.Request(
                sourceUrl = "https://catalog.example.org/manifest.json",
                contentContext = context
            )
        )

        assertEquals("series.42:1:3", lookedUpId)
        assertTrue(result is MobsterExtractionEngine.Attempt.Success)
        assertEquals(
            "https://cdn.example.org/episode/3.mp4",
            (result as MobsterExtractionEngine.Attempt.Success).descriptor.mediaUrl
        )
    }

    @Test fun catalogueRequestDoesNotFallThroughToGenericExtractor() = runBlocking {
        val context = CatalogContentContext(
            addonManifestUrl = "https://catalog.example.org/manifest.json",
            metaId = "movie.42",
            streamVideoId = "movie.42",
            contentType = "movie"
        )
        val engine = MobsterExtractionEngine.Engine(
            registry = MobsterExtractionEngine.ProviderRegistry(),
            catalogStreamAdapter = StremioCatalogStreamAdapter { null }
        )

        val result = engine.resolve(
            MobsterExtractionEngine.Request(
                sourceUrl = "https://catalog.example.org/manifest.json",
                contentContext = context
            )
        )

        assertTrue(result is MobsterExtractionEngine.Attempt.Failure)
        assertEquals(
            "catalog_source_unavailable",
            (result as MobsterExtractionEngine.Attempt.Failure).code
        )
    }
}
