package com.inzyhere.universalvideoextractor

import java.net.URI

/** Durable session information is identity/metadata, never a resolved transport. */
internal object VideoHandoffRetentionPolicy {
    fun stableIdentity(url: String, knownPublic: Boolean, nativeReference: Boolean): Boolean {
        if (url.length !in 1..2048 || url.any { it.isWhitespace() || it.isISOControl() || it == '\\' })
            return false
        val uri = runCatching { URI(url) }.getOrNull() ?: return false
        if (uri.scheme in setOf("content", "file")) return uri.isAbsolute &&
            uri.rawUserInfo == null && uri.rawQuery == null && uri.rawFragment == null
        if (uri.scheme !in setOf("http", "https") || uri.host.isNullOrBlank() ||
            uri.rawUserInfo != null || uri.rawFragment != null) return false
        // Verified canonical public/native identities may contain an identity query.
        // Unknown direct URLs are retained only without query credentials.
        return knownPublic || nativeReference || uri.rawQuery == null
    }

    fun sameOccurrence(retainedPlaylist: String?, retainedPosition: Int?,
                       requestedPlaylist: String?, requestedPosition: Int?): Boolean =
        retainedPlaylist == requestedPlaylist && retainedPosition == requestedPosition
}
