package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], manifest = Config.NONE)
class StremioBuiltInSourceRegistryTest {
    @Test fun metadataOnlyManifestCanPowerMovieAndSeriesBrowsing() {
        val manifest = StremioAddonManifest.parse(
            "https://v3-cinemeta.strem.io/manifest.json",
            """
            {
              "id":"com.linvo.cinemeta",
              "name":"Cinemeta",
              "version":"3.0.0",
              "resources":["catalog","meta"],
              "types":["movie","series"],
              "catalogs":[
                {"type":"movie","id":"top","name":"Popular Movies"},
                {"type":"series","id":"top","name":"Popular Series"}
              ]
            }
            """.trimIndent()
        )

        assertNotNull(manifest)
        assertTrue(requireNotNull(manifest).canBrowseCatalogue())
        assertFalse(requireNotNull(manifest).canResolveCatalogueContent())
        assertEquals(2, requireNotNull(manifest).catalogs.size)
    }

    @Test fun kitsuManifestIsCatalogueOnlyAndAnimeIsSupported() {
        val source = StremioBuiltInSourceRegistry.catalogueSource("kitsu-anime")
        assertNotNull(source)
        assertEquals("https://anime-kitsu.strem.fun/manifest.json", requireNotNull(source).manifestUrl)
        val manifest = StremioAddonManifest.parse(
            requireNotNull(source).manifestUrl,
            """{"id":"community.anime.kitsu","name":"Anime Kitsu","version":"0.0.10",
                "resources":["catalog","meta","subtitles"],"types":["anime","movie","series"],
                "catalogs":[{"type":"anime","id":"kitsu-anime-trending","name":"Kitsu Trending"}]}"""
        )
        assertNotNull(manifest)
        assertTrue(requireNotNull(manifest).canBrowseCatalogue())
        assertFalse(requireNotNull(manifest).canResolveCatalogueContent())
        assertEquals("anime", requireNotNull(manifest).catalogs.single().type)
    }

    @Test fun catalogueSourceIsBuiltInAndPlaybackAllowlistIsNotImplicitlyEnabled() {
        val source = StremioBuiltInSourceRegistry.catalogueSource("cinemeta")

        assertNotNull(source)
        assertEquals(
            "https://v3-cinemeta.strem.io/manifest.json",
            requireNotNull(source).manifestUrl
        )
        assertNotNull(StremioBuiltInSourceRegistry.catalogueSource("kitsu-anime"))
        assertTrue(StremioBuiltInSourceRegistry.playbackSources.isEmpty())
        assertEquals(null, StremioBuiltInSourceRegistry.catalogueSource("user-added"))
    }
}
