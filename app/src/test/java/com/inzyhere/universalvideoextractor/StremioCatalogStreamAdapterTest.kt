package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], manifest = Config.NONE)
class StremioCatalogStreamAdapterTest {
    private val context = CatalogContentContext(
        addonManifestUrl = "https://catalog.example.org/manifest.json",
        metaId = "movie.123",
        streamVideoId = "movie.123",
        contentType = "movie"
    )

    @Test fun mapsReturnedHlsStreamIntoPlayableDescriptor() = kotlinx.coroutines.runBlocking {
        val adapter = StremioCatalogStreamAdapter {
            listOf(
                StremioCatalogApi.Stream(
                    name = "Example source",
                    title = "Example movie",
                    url = "https://cdn.example.org/movie/master.m3u8",
                    externalUrl = null
                )
            )
        }
        val result = adapter.extract(
            MobsterExtractionEngine.Request(
                sourceUrl = context.addonManifestUrl,
                contentContext = context
            )
        )
        assertTrue(result is MobsterExtractionEngine.Attempt.Success)
        val descriptor = (result as MobsterExtractionEngine.Attempt.Success).descriptor
        assertEquals("stremio-catalog", descriptor.providerId)
        assertEquals("https://cdn.example.org/movie/master.m3u8", descriptor.mediaUrl)
        assertEquals(MobsterExtractionEngine.DeliveryType.HLS, descriptor.deliveryType)
        assertEquals("Example movie", descriptor.title)
        assertTrue(descriptor.isPlayable())
    }

    @Test fun rejectsInvalidCatalogueIdentityBeforeLookup() = kotlinx.coroutines.runBlocking {
        var lookupCalled = false
        val adapter = StremioCatalogStreamAdapter {
            lookupCalled = true
            emptyList()
        }
        val invalid = context.copy(streamVideoId = "../private")
        val result = adapter.extract(
            MobsterExtractionEngine.Request(
                sourceUrl = context.addonManifestUrl,
                contentContext = invalid
            )
        )
        assertTrue(result is MobsterExtractionEngine.Attempt.Failure)
        assertEquals(false, lookupCalled)
    }

    @Test fun rejectsWhenNoDirectPlayableStreamExists() = kotlinx.coroutines.runBlocking {
        val adapter = StremioCatalogStreamAdapter {
            listOf(
                StremioCatalogApi.Stream(
                    name = "Unsupported",
                    title = "Torrent",
                    url = null,
                    externalUrl = null
                )
            )
        }
        val result = adapter.extract(
            MobsterExtractionEngine.Request(
                sourceUrl = context.addonManifestUrl,
                contentContext = context
            )
        )
        assertTrue(result is MobsterExtractionEngine.Attempt.Failure)
    }
}
