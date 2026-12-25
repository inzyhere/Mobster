package com.inzyhere.universalvideoextractor

import java.io.IOException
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

    @Test fun pseudonymIsStableAndNotRawAccountId() {
        val owner = "11111111-1111-4111-8111-111111111111"
        val stable = MobsterKlipyClient.customerId(owner)
        assertEquals(64, stable.length)
        assertNotEquals(owner, stable)
        assertEquals(stable, MobsterKlipyClient.customerId(owner))
        assertNotEquals(stable, MobsterKlipyClient.customerId("other"))
    }
}
