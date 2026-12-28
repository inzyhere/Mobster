package com.inzyhere.universalvideoextractor

import java.net.URI
import java.security.MessageDigest
import java.util.UUID

/** A cache key is not authorization. Call only after the authenticated asset
 * grant succeeded. Legacy/mutable object paths and unsigned provider media
 * deliberately cannot opt into the native private image cache. */
internal fun mobsterImmutableImageKey(owner: String, generation: Long, asset: String,
                                      grantedUrl: String, rendition: String): String? {
    val assetId = runCatching { UUID.fromString(asset).toString() }.getOrNull()
        ?.takeIf { it == asset } ?: return null
    if (owner.isBlank() || generation < 0 || rendition !in setOf("full", "grid", "avatar")) return null
    val uri = runCatching { URI(grantedUrl) }.getOrNull() ?: return null
    if (uri.scheme != "https" || uri.host.isNullOrBlank() || uri.rawUserInfo != null ||
        uri.rawFragment != null || uri.port !in setOf(-1, 443)) return null
    // The verified Neon media delivery contract uses immutable content-ID and
    // SHA-256 object keys. A rotated signature is not a new image.
    val path = uri.path ?: return null
    val image = Regex("(?:^|/)private/fluxhub/immutable/([0-9a-f-]{36})/([0-9a-f]{64})$")
        .find(path) ?: return null
    if (image.groupValues[1] != assetId) return null
    val scoped = listOf(owner, generation.toString(), uri.host.lowercase(), assetId, image.groupValues[2], rendition)
        .joinToString("|") { "${it.length}:$it" }
    return "mobster-authorized-image:" + MessageDigest.getInstance("SHA-256")
        .digest(scoped.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }
}
