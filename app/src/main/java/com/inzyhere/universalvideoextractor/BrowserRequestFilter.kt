package com.inzyhere.universalvideoextractor

import android.webkit.WebResourceResponse
import java.io.ByteArrayInputStream

/**
 * Conservative host-based request policy for the in-app WebView.
 * It is intentionally not a complete ad blocker.
 */
internal object BrowserRequestFilter {
    private val adDomains = setOf(
        "doubleclick.net",
        "googlesyndication.com",
        "googleadservices.com",
        "adservice.google.com",
        "amazon-adsystem.com",
        "adnxs.com",
        "adsrvr.org",
        "criteo.com",
        "taboola.com",
        "outbrain.com",
        "pubmatic.com",
        "rubiconproject.com",
        "openx.net"
    )

    private val trackingDomains = setOf(
        "google-analytics.com",
        "analytics.google.com",
        "hotjar.com",
        "segment.io",
        "segment.com",
        "fullstory.com",
        "clarity.ms",
        "bat.bing.com",
        "scorecardresearch.com",
        "quantserve.com",
        "analytics.tiktok.com"
    )

    private fun matchesKnownDomain(host: String, domains: Set<String>): Boolean {
        val normalized = host.trim().trimEnd('.').lowercase()
        if (normalized.isBlank()) return false
        return domains.any { domain -> normalized == domain || normalized.endsWith(".$domain") }
    }

    fun isKnownAdServingHost(host: String): Boolean = matchesKnownDomain(host, adDomains)

    fun isKnownTrackingHost(host: String): Boolean = matchesKnownDomain(host, trackingDomains)

    /** Main-frame navigation and non-web schemes are never blocked. */
    fun shouldBlock(isMainFrame: Boolean, scheme: String?, host: String): Boolean {
        if (isMainFrame) return false
        val normalizedScheme = scheme.orEmpty().lowercase()
        if (normalizedScheme != "http" && normalizedScheme != "https") return false
        return isKnownAdServingHost(host) || isKnownTrackingHost(host)
    }

    /** Mirrors the browser's existing media-request recognition without changing its scope. */
    fun isMediaCandidate(host: String, path: String, query: String): Boolean {
        val normalizedHost = host.lowercase()
        val normalizedPath = path.lowercase()
        val normalizedQuery = query.lowercase()
        val mediaExtension = Regex("""\.(?:m3u8|mpd|mp4|m4v|webm|mov|mp3|m4a|aac|ogg)(?:$|/)""")
            .containsMatchIn(normalizedPath)
        val mimeQuery = Regex("""(?:^|&)mime=(?:audio|video)(?:%2f|/)""")
            .containsMatchIn(normalizedQuery)
        val youtubeMedia = normalizedHost.endsWith(".googlevideo.com") &&
            normalizedPath.startsWith("/videoplayback")
        return mediaExtension || mimeQuery || youtubeMedia
    }

    fun blockedResponse(): WebResourceResponse = WebResourceResponse(
        "text/plain",
        "UTF-8",
        204,
        "No Content",
        emptyMap(),
        ByteArrayInputStream(ByteArray(0))
    )
}
