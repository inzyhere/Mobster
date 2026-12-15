package com.inzyhere.universalvideoextractor

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream

/** Limits apply to decoded response bytes, even when Content-Length is absent. */
internal object AccountResponseLimits {
    const val SEARCH_BYTES = 2 * 1024 * 1024
    const val JSON_BYTES = 8 * 1024 * 1024
    const val ERROR_BYTES = 64 * 1024

    fun successLimit(path: String): Int =
        if (path.startsWith("/search?") || path == "/search/history") SEARCH_BYTES else JSON_BYTES

    fun read(input: InputStream, contentLength: Long, maxBytes: Int): String {
        require(maxBytes > 0)
        if (contentLength > maxBytes) throw IOException("Account response exceeds size limit")
        val output = ByteArrayOutputStream(minOf(maxBytes, 8192))
        val buffer = ByteArray(8192)
        while (true) {
            val count = input.read(buffer)
            if (count < 0) break
            if (count == 0) continue
            if (count > maxBytes - output.size()) throw IOException("Account response exceeds size limit")
            output.write(buffer, 0, count)
        }
        return output.toString(Charsets.UTF_8.name())
    }
}
