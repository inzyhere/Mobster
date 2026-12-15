package com.inzyhere.universalvideoextractor

import java.io.IOException
import java.net.URI
import java.util.Base64

/**
 * One source's renewable VOD capability. Claims are used only to compare
 * package identity and expiry, never to authorize access (the API does that).
 * The signature and exact requested relative path remain server-validated.
 */
internal class NativeHlsRenewal(
    private val origin: URI,
    private val viewer: String,
    private val source: String,
    private val item: String,
    private val elapsedMs: () -> Long,
    private val epochSeconds: () -> Long,
    private val initialDeadlineMs: Long? = null,
    private val refresh: () -> Fresh?
) {
    data class Fresh(val url: String, val ttlSeconds: Int)
    private data class Scope(val packageId: String, val asset: String,
                             val viewer: String, val source: String, val item: String)
    private data class Request(val uri: URI, val token: String, val scope: Scope,
                               val expiry: Long, val relative: String)
    private var current: Request? = null
    private var deadlineMs = 0L
    private var retryAfterMs = 0L

    private fun parse(uri: URI): Request? {
        if (uri.scheme != "https" || !uri.host.equals(origin.host, ignoreCase = true) ||
            uri.port != origin.port || uri.rawUserInfo != null || uri.rawFragment != null ||
            uri.rawQuery != null) return null
        val path = PATH.matchEntire(uri.rawPath.orEmpty()) ?: return null
        val token = path.groupValues[1]
        val claims = try {
            val body = token.substringBefore('.')
            CLAIMS.matchEntire(String(Base64.getUrlDecoder().decode(body), Charsets.US_ASCII))
                ?: return null
        } catch (_: IllegalArgumentException) { return null }
        val (pkg, asset, who, kind, target, expiryText) = claims.destructured
        if (who != viewer || kind != source || target != item ||
            (kind == "catalogue_asset" && asset != target)) return null
        val expiry = expiryText.toLongOrNull() ?: return null
        return Request(uri, token, Scope(pkg, asset, who, kind, target), expiry, path.groupValues[2])
    }

    /** Called on a Media3 loader thread. All playlist/segment opens share this instance. */
    @Synchronized
    @Throws(IOException::class)
    fun resolve(uri: URI): URI {
        val requested = parse(uri) ?: throw IOException("Invalid native HLS resource")
        var now = elapsedMs()
        val original = current
        if (original == null) {
            current = requested
            // The resolver captures issuance before the network request.
            // Legacy callers without that timestamp use signed wall-clock expiry.
            deadlineMs = initialDeadlineMs?.coerceAtMost(now + 300_000L)
                ?: (now + (requested.expiry - epochSeconds()).coerceIn(0L, 300L) * 1000L)
        } else if (original.scope != requested.scope) {
            throw IOException("Native HLS package changed")
        }
        if (deadlineMs - now <= 90_000L && now >= retryAfterMs) {
            val started = now
            val fresh = refresh()
            now = elapsedMs()
            val replacement = fresh?.takeIf { it.ttlSeconds in 1..300 }?.let {
                try { parse(URI(it.url)) } catch (_: IllegalArgumentException) { null }
                catch (_: java.net.URISyntaxException) { null }
            }
            if (replacement != null && replacement.scope == requested.scope &&
                replacement.relative == "master.m3u8" && replacement.expiry >= requireNotNull(current).expiry &&
                started + fresh.ttlSeconds * 1000L - now > 90_000L) {
                current = replacement
                deadlineMs = started + fresh.ttlSeconds * 1000L
                retryAfterMs = 0L
            } else {
                retryAfterMs = now + 5_000L
            }
        }
        // The backend needs at least 60 seconds for a segment redirect.
        // Reserve five seconds for transport/clock variance.
        if (deadlineMs - now <= 65_000L) throw IOException("Native HLS renewal unavailable")
        val selected = requireNotNull(current)
        if (selected.token == requested.token) return uri
        return URI("https", null, origin.host, origin.port,
            "/v1/media/hls/${selected.token}/${requested.relative}", null, null)
    }

    companion object {
        private const val UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
        private val PATH = Regex("/v1/media/hls/([A-Za-z0-9_-]{1,900}\\.[A-Za-z0-9_-]{43})/(master\\.m3u8|(?:144|240|360|480|720|1080)/(?:index\\.m3u8|seg[0-9]{3}\\.ts))")
        private val CLAIMS = Regex("""\["($UUID)","($UUID)","($UUID)","(catalogue_asset|social_post)","($UUID)",([0-9]{1,12})\]""")
    }
}
