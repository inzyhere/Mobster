package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterSearchAccountApiTest {
    @Test fun onlySameHttpsOriginCanReceiveAccountCredentials() {
        assertTrue(MobsterSearchAccountApi.sameOrigin("https://api.example.org/", "https://api.example.org:443"))
        for (other in listOf("http://api.example.org","https://other.example.org","https://api.example.org:8443",
            "https://user@api.example.org","https://api.example.org/v1","https://api.example.org?x=1"))
            assertFalse(MobsterSearchAccountApi.sameOrigin(other,"https://api.example.org"))
    }
}
