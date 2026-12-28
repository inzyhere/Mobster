package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterImmutableImageKeyTest {
    private val asset = "e207a929-6d7f-4bfa-bc68-575d9e2cbf19"
    private val digest = "a".repeat(64)
    private fun url(hash: String=digest, id:String=asset, signature:String="a") =
        "https://storage.example.test/bucket/private/fluxhub/immutable/$id/$hash?X-Amz-Signature=$signature"

    @Test fun renewedGrantUsesSameScopedImmutableImageKey() {
        val a = mobsterImmutableImageKey("viewer", 1, asset, url(), "full")
        val b = mobsterImmutableImageKey("viewer", 1, asset, url(signature="b"), "full")
        assertNotNull(a)
        assertEquals(a,b)
        assertFalse(a!!.contains("viewer"))
        assertFalse(a.contains("Signature"))
    }

    @Test fun sessionAccountRenditionAndContentVersionAreDistinct() {
        val a = mobsterImmutableImageKey("viewer", 1, asset, url(), "full")
        assertNotEquals(a,mobsterImmutableImageKey("another",1,asset,url(),"full"))
        assertNotEquals(a,mobsterImmutableImageKey("viewer",2,asset,url(),"full"))
        assertNotEquals(a,mobsterImmutableImageKey("viewer",1,asset,url(),"grid"))
        assertNotEquals(a,mobsterImmutableImageKey("viewer",1,asset,url("b".repeat(64)),"full"))
    }

    @Test fun avatarsReuseOnlyFreshAuthorizedImmutableVersionAndNeverShareOtherRenditions() {
        val a = mobsterImmutableImageKey("viewer",1,asset,url(),"avatar")
        assertNotNull(a)
        assertEquals(a,mobsterImmutableImageKey("viewer",1,asset,url(signature="renewed"),"avatar"))
        assertNotEquals(a,mobsterImmutableImageKey("viewer",1,asset,url(),"grid"))
        assertNotEquals(a,mobsterImmutableImageKey("viewer",2,asset,url(),"avatar"))
        assertNull(mobsterImmutableImageKey("viewer",1,asset,"https://storage.example.test/avatar.jpg?token=x","avatar"))
    }

    @Test fun arbitraryMutableOrMismatchedMediaCannotUseCache() {
        assertNull(mobsterImmutableImageKey("viewer",1,asset,"https://storage.example.test/unverified.jpg?token=x","full"))
        assertNull(mobsterImmutableImageKey("viewer",1,asset,url(id="00000000-0000-4000-8000-000000000000"),"full"))
        assertNull(mobsterImmutableImageKey("viewer",1,asset,url().replace("https:","http:"),"full"))
        assertNull(mobsterImmutableImageKey("viewer",1,asset,url().replace("storage.example.test","account@storage.example.test"),"full"))
    }
}
