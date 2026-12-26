package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterLiveWssEndpointTest {
    private val room="11111111-1111-4111-8111-111111111111"
    private val token="x".repeat(43)
    @Test fun fixedSecureSameHostAndLoopbackOnly() {
        assertEquals("wss://live.example.org/ingest/$room",
            MobsterLiveWssEndpoint.remote("wss://live.example.org","https://live.example.org",room))
        assertEquals("rtmp://127.0.0.1:32123/$room?user=publisher&pass=$token",
            MobsterLiveWssEndpoint.local(32123,room,token))
    }
    @Test fun rejectsCredentialsAlternateHostPortAndQuery() {
        for(url in listOf("ws://live.example.org","wss://other.example.org","wss://live.example.org:8080",
            "wss://user@live.example.org","wss://live.example.org/path","wss://live.example.org?x=1"))
            assertThrows(IllegalArgumentException::class.java) {
                MobsterLiveWssEndpoint.remote(url,"https://live.example.org",room)
            }
        assertThrows(IllegalArgumentException::class.java) { MobsterLiveWssEndpoint.local(0,room,token) }
        assertThrows(IllegalArgumentException::class.java) { MobsterLiveWssEndpoint.local(32123,room,"invalid") }
    }
}
