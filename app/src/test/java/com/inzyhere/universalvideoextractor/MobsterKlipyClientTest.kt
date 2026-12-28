package com.inzyhere.universalvideoextractor

import java.io.IOException
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.CancellationException
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class MobsterKlipyClientTest {
    private fun gif(slug: String, url: String = "https://static.klipy.com/a.gif?tracking=keep") =
        JSONObject().put("slug", slug).put("type", "gif").put("title", "Reaction")
            .put("username", "creator").put("sourceUrl", "https://example.org/credit")
            .put("file", JSONObject().put("sm", JSONObject().put("gif", JSONObject().put("url", url))))

    private fun response(vararg items: JSONObject) = JSONObject().put("result", true)
        .put("data", JSONObject().put("data", JSONArray(items.toList())).put("has_next", true))

    @Test fun providerOrderDuplicatesAndOriginalUrlsArePreserved() {
        val page = MobsterKlipyClient.parsePage(response(gif("two"), gif("one"), gif("two")), 1, "clap")
        assertEquals(listOf("two", "one", "two"), page.items.map { it.id })
        assertEquals("https://static.klipy.com/a.gif?tracking=keep", page.items.first().url)
        assertEquals("creator · example.org", page.items.first().attribution)
        assertEquals("clap", page.items.first().searchQuery)
        assertEquals(2, page.nextPage)
        assertNull(MobsterKlipyClient.parsePage(response(gif("ok")), 30).nextPage)
    }

    @Test fun malformedOrSponsoredRowsFailWholePage() {
        val invalid = listOf(
            gif("../slug"), gif("bad", "https://static.klipy.com.evil.org/a.gif"),
            gif("bad", "https://static.klipy.com@evil.org/a.gif"),
            gif("bad", "http://static.klipy.com/a.gif"),
            gif("bad", "https://static.klipy.com/not-a-gif.html"),
            JSONObject().put("type", "ad"))
        invalid.forEach { row ->
            assertThrows(IOException::class.java) { MobsterKlipyClient.parsePage(response(gif("ok"), row), 0) }
        }
        assertThrows(IOException::class.java) {
            MobsterKlipyClient.parsePage(response(gif("ok")).put("advertisement", JSONObject()), 0)
        }
    }

    @Test fun selectedGifDeliveryRoundTripsOriginalUrlsWithoutLookup() {
        val selected = MobsterKlipyClient.parsePage(response(gif("two")), 0).items.single()
        val reference = selected.reference(includeDelivery = true)
        assertEquals(selected.id, reference.gifFromReference()?.id)
        assertEquals(selected.url, reference.gifFromReference()?.url)
        assertEquals(selected.previewUrl, reference.gifFromReference()?.previewUrl)
        val altered = JSONObject(reference.toString())
        altered.getJSONObject("delivery").put("url", "https://evil.example/a.gif")
        assertNull(altered.gifFromReference())
        assertNull(selected.reference().gifFromReference())
    }

    @Test fun pickerUsesAnimatedSmallPreviewInsteadOfJpeg() {
        val row = gif("small")
        row.getJSONObject("file").put("xs", JSONObject()
            .put("gif", JSONObject().put("url", "https://static1.klipy.com/preview.gif?track=keep"))
            .put("jpg", JSONObject().put("url", "https://static1.klipy.com/still.jpg")))
        val parsed = MobsterKlipyClient.parsePage(response(row), 0).items.single()
        assertEquals("https://static1.klipy.com/preview.gif?track=keep", parsed.previewUrl)
    }

    @Test fun backblazeGuidanceUsesSafeSpecificCodes() {
        assertTrue(creatorB2ErrorMessage("b2_prefix_scope").contains("prefix"))
        assertTrue(creatorB2ErrorMessage("b2_bucket_listing").contains("Allow List All Bucket Names"))
        assertTrue(creatorB2ErrorMessage("b2_bucket_scope").contains("one private bucket"))
        assertFalse(creatorB2ErrorMessage("unexpected secret").contains("secret"))
    }

    @Test fun clientConfigurationIsExplicitValidatedAndFailClosed() {
        fun capability(key: Any = "client-test") = JSONObject()
            .put("enabled", true).put("directClient", true).put("source", "klipy")
            .put("clientAppKey", key)
        assertEquals("client-test", MobsterKlipyClient.clientKeyFromConfig(capability()))
        assertNull(MobsterKlipyClient.clientKeyFromConfig(JSONObject().put("enabled", false)))
        assertNull(MobsterKlipyClient.clientKeyFromConfig(capability().put("enabled", false)))
        assertNull(MobsterKlipyClient.clientKeyFromConfig(capability().put("directClient", false)))
        assertNull(MobsterKlipyClient.clientKeyFromConfig(capability().put("source", "gifs_so")))
        assertNull(MobsterKlipyClient.clientKeyFromConfig(capability().apply { remove("clientAppKey") }))
        for (bad in listOf("", "bad key", "../path", "a".repeat(181), JSONObject.NULL, 123)) {
            assertNull(MobsterKlipyClient.clientKeyFromConfig(capability(bad)))
        }
        // Previous response cannot serve as a fallback key in a new operation.
        assertNull(MobsterKlipyClient.clientKeyFromConfig(JSONObject().put("enabled", true)))
    }

    @Test fun pseudonymIsStableAndNotRawAccountId() {
        val owner = "11111111-1111-4111-8111-111111111111"
        val stable = MobsterKlipyClient.customerId(owner)
        assertEquals(64, stable.length)
        assertNotEquals(owner, stable)
        assertEquals(stable, MobsterKlipyClient.customerId(owner))
        assertNotEquals(stable, MobsterKlipyClient.customerId("other"))
    }
    @Test fun allExpressionFormatsPreserveOriginalDeliveryAndIdentity() {
        val sticker=JSONObject().put("slug","same").put("type","sticker")
            .put("file",JSONObject().put("sm",JSONObject().put("webp",
                JSONObject().put("url","https://static.klipy.com/sticker.webp?track=exact"))))
        val meme=JSONObject().put("slug","same").put("type","static-meme")
            .put("file",JSONObject().put("sm",JSONObject().put("png",
                JSONObject().put("url","https://static.klipy.com/meme.png"))))
        val clip=JSONObject().put("slug","same").put("type","clip")
            .put("file",JSONObject().put("mp4","https://static.klipy.com/test.mp4?token=keep")
                .put("webp","https://static.klipy.com/preview.webp"))
        val items=listOf(
            MobsterKlipyClient.parsePage(response(sticker),0,kind=MobsterExpressionKind.STICKER).items.single(),
            MobsterKlipyClient.parsePage(response(meme),0,kind=MobsterExpressionKind.MEME).items.single(),
            MobsterKlipyClient.parsePage(response(clip),0,kind=MobsterExpressionKind.CLIP).items.single())
        assertEquals(3,items.map { it.identity }.distinct().size)
        items.forEach { value ->
            val restored=requireNotNull(value.reference(true).gifFromReference())
            assertEquals(value.kind,restored.kind)
            assertEquals(value.url,restored.url)
            assertEquals(value.clipUrl,restored.clipUrl)
        }
        assertThrows(IOException::class.java) {
            MobsterKlipyClient.parsePage(response(clip),0,kind=MobsterExpressionKind.STICKER)
        }
        val forged=items.last().reference(true)
        forged.getJSONObject("delivery").put("clipUrl","https://evil.test/a.mp4")
        assertNull(forged.gifFromReference())
    }

    @Test fun olderCapabilityRemainsGifOnlyAndNewCapabilityAllowsKinds() {
        assertEquals(setOf(MobsterExpressionKind.GIF),MobsterKlipyClient.kindsFromConfig(JSONObject()))
        val kinds=JSONObject().put("mediaKinds",JSONArray(listOf("gif","sticker","clip","static-meme","invalid")))
        assertEquals(MobsterExpressionKind.entries.toSet(),MobsterKlipyClient.kindsFromConfig(kinds))
    }


    @Test fun oneFailedCategoryDoesNotEraseOtherResultsOrSkipAPage() = runBlocking {
        val kinds=MobsterExpressionKind.entries.toList()
        val result=MobsterKlipyClient.searchLanes(kinds) { kind ->
            when(kind) {
                MobsterExpressionKind.CLIP -> throw IOException("timeout")
                MobsterExpressionKind.GIF -> MobsterKlipyClient.parsePage(response(gif("two"),gif("one"),gif("two")),0)
                else -> MobsterKlipyClient.Page(emptyList(),null)
            }
        }
        assertEquals(listOf("two","one","two"),result.items.map { it.id })
        assertEquals(setOf(MobsterExpressionKind.CLIP),result.failedKinds)
        assertNull(result.nextPage)
        assertTrue(result.nextKinds.isEmpty())
        val allFailed=MobsterKlipyClient.searchLanes(kinds) { throw IOException("unavailable") }
        assertEquals(kinds.toSet(),allFailed.failedKinds)
        assertTrue(allFailed.items.isEmpty())
    }

    @Test fun nullOrInvalidOptionalVariantFallsBackToExactOriginalUrl() {
        val row=gif("reaction")
        row.getJSONObject("file").getJSONObject("sm").put("webp",JSONObject.NULL)
        assertEquals("https://static.klipy.com/a.gif?tracking=keep",
            MobsterKlipyClient.parsePage(response(row),0).items.single().url)
        row.getJSONObject("file").getJSONObject("sm").put("webp",JSONObject().put("url","https://bad.example/no.webp"))
        assertEquals("https://static.klipy.com/a.gif?tracking=keep",
            MobsterKlipyClient.parsePage(response(row),0).items.single().url)
        val clip=JSONObject().put("slug","clip").put("type","clip")
            .put("file",JSONObject().put("mp4","https://static.klipy.com/clip.mp4").put("webp",JSONObject.NULL))
            .put("preview_url","https://static.klipy.com/preview.gif?tracking=keep")
        val selected=MobsterKlipyClient.parsePage(response(clip),0,kind=MobsterExpressionKind.CLIP).items.single()
        assertEquals("https://static.klipy.com/preview.gif?tracking=keep",selected.previewUrl)
    }
}
