package com.inzyhere.universalvideoextractor

import java.net.URI
import java.util.Locale

/** Provider pages are metadata identities, not an entitlement to their native streams. */
internal object NativePlaybackAccess {
    const val ERROR_CODE = "native_stream_unavailable"
    const val MESSAGE = "No authorized native stream is available for this source."

    fun requiresAuthorizedStream(url: String): Boolean {
        val uri = runCatching { URI(url) }.getOrNull() ?: return false
        if (uri.scheme?.lowercase(Locale.ROOT) !in setOf("http", "https")) return false
        val host = uri.host?.lowercase(Locale.ROOT)?.trimEnd('.') ?: return false
        return listOf("youtube.com", "youtu.be", "youtube-nocookie.com", "googlevideo.com")
            .any { host == it || host.endsWith(".$it") }
    }
}
