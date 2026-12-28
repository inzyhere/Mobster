package com.inzyhere.universalvideoextractor

import java.net.URI
import java.util.UUID

/** Derive an account-authorized cover reference only from a stable native identity. */
internal fun nativeMusicCoverReference(media: String, apiBase: String): String? {
    val base = apiBase.trimEnd('/')
    val uri = runCatching { URI(base) }.getOrNull() ?: return null
    if (uri.scheme != "https" || uri.host.isNullOrBlank() || uri.rawUserInfo != null ||
        uri.rawQuery != null || uri.rawFragment != null || uri.port !in setOf(-1, 443)) return null
    val asset = "$base/v1/community/assets/"
    val post = "$base/v1/community/media/"
    fun canonical(raw: String): Boolean = runCatching { UUID.fromString(raw).toString() == raw }.getOrDefault(false)
    if (media.startsWith("mobster-audio:")) {
        val id = media.removePrefix("mobster-audio:")
        return if (canonical(id)) asset + id else null
    }
    return listOf(asset, post).firstOrNull { media.startsWith(it) && canonical(media.removePrefix(it)) }?.let { media }
}

/** Audio has a cover derivative, never a video-frame fallback. */
internal fun nativePosterCanReadMedia(kind: String, audioOnly: Boolean): Boolean = !audioOnly && kind == "video"
