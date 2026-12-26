package com.inzyhere.universalvideoextractor

import java.net.URI
import java.util.UUID

/** The only external publisher endpoint is the configured protected WSS edge.
 * Raw RTMP never leaves the device loopback socket. */
internal object MobsterLiveWssEndpoint {
    fun remote(origin: String, hlsOrigin: String, room: String): String {
        val root=URI(origin)
        val hls=URI(hlsOrigin)
        require(root.scheme=="wss" && root.host!=null && root.port in setOf(-1,443) &&
            root.rawPath.isEmpty() && root.rawUserInfo==null && root.rawQuery==null && root.rawFragment==null)
        require(hls.scheme=="https" && hls.host.equals(root.host,ignoreCase=true) &&
            hls.port in setOf(-1,443) && hls.rawPath.isEmpty() && hls.rawUserInfo==null &&
            hls.rawQuery==null && hls.rawFragment==null)
        require(UUID.fromString(room).toString()==room)
        return "$origin/ingest/$room"
    }
    fun local(port: Int, room: String, grant: String): String {
        require(port in 1..65535 && UUID.fromString(room).toString()==room)
        require(grant.matches(Regex("[A-Za-z0-9_-]{43}")))
        return "rtmp://127.0.0.1:$port/$room?user=publisher&pass=$grant"
    }
}
