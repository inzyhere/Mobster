package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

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

    @Test fun catalogueSourceIsBuiltInAndPlaybackAllowlistIsNotImplicitlyEnabled() {
        val source = StremioBuiltInSourceRegistry.catalogueSource("cinemeta")

        assertNotNull(source)
        assertEquals(
            "https://v3-cinemeta.strem.io/manifest.json",
            requireNotNull(source).manifestUrl
        )
        assertTrue(StremioBuiltInSourceRegistry.playbackSources.isEmpty())
        assertEquals(null, StremioBuiltInSourceRegistry.catalogueSource("user-added"))
    }
}
