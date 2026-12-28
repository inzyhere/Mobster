package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class MobsterWarmSurfaceCacheTest {
    private val owner = MobsterSurfaceMemoryCache.Scope("owner", 1)
    @Test fun ageRevisionAndAppendNeverRenewFreshness() {
        var now = 100L
        val cache = MobsterSurfaceMemoryCache({ now }, freshMs = 10, retainMs = 50)
        val ticket = cache.ticket(owner)
        assertTrue(cache.put(ticket, "inbox", 8, "first", true))
        assertTrue(cache.read(owner, "inbox", 8)!!.fresh)
        assertFalse(cache.read(owner, "inbox", 9)!!.fresh)
        now += 11
        assertTrue(cache.put(ticket, "inbox", 9, "more", false))
        assertFalse(cache.read(owner, "inbox", 8)!!.fresh)
        assertEquals(8L, cache.read(owner, "inbox", 9)!!.revision)
        now += 40
        assertNull(cache.read(owner, "inbox", 8))
    }
    @Test fun accountChangeAndMutationFenceRejectOldWrites() {
        val cache = MobsterSurfaceMemoryCache({ 0L })
        val old = cache.ticket(owner)
        assertTrue(cache.put(old, "inbox", 0, "a", true))
        cache.invalidate(owner, "inbox")
        assertFalse(cache.put(old, "inbox", 0, "delayed", true))
        val replacement = cache.ticket(owner)
        assertTrue(cache.put(replacement, "inbox", 1, "b", true))
        val other = owner.copy(generation = 2)
        assertNull(cache.read(other, "inbox", 1))
        assertFalse(cache.put(replacement, "inbox", 1, "late", true))
        cache.clear()
        assertNull(cache.read(other, "inbox", 1))
    }
    @Test fun lruEvictsOldestAndOversizedPayloadIsRejected() {
        val cache = MobsterSurfaceMemoryCache({ 0L }, capacity = 2)
        val ticket = cache.ticket(owner)
        assertTrue(cache.put(ticket, "a", 0, "1", true))
        assertTrue(cache.put(ticket, "b", 0, "2", true))
        assertNotNull(cache.read(owner, "a", 0))
        assertTrue(cache.put(ticket, "c", 0, "3", true))
        assertNull(cache.read(owner, "b", 0))
        assertFalse(cache.put(ticket, "c", 0, "x".repeat(256_001), true))
    }
    @Test fun notificationProjectionNeverRetainsGrantsOrLiveRoom() {
        val row = JSONObject().put("id","id").put("actorId","actor").put("kind","post_like")
            .put("actorName","Creator").put("read",false).put("externalDiscussion",true)
            .put("contentTitle","Public video").put("commentPreview","A reply").put("grant","secret")
            .put("url","https://example.invalid/private")
        val value = MobsterNotificationSnapshot.encode(listOf(row), "next")!!
        assertFalse(value.contains("secret"));assertFalse(value.contains("https://"))
        val page = MobsterNotificationSnapshot.decode(value)!!
        assertEquals("next", page.cursor)
        assertEquals("Creator", page.rows.single().getString("actorName"))
        assertTrue(page.rows.single().getBoolean("externalDiscussion"))
        assertEquals("A reply", page.rows.single().getString("commentPreview"))
        assertNull(MobsterNotificationSnapshot.encode(listOf(row.put("kind","creator_live")),null))
    }
}
