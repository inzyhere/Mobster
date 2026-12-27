package com.inzyhere.universalvideoextractor

/** Only explicit HTTPS creator images are handed between playback destinations. */
internal fun validatedPlaybackAvatar(raw: String?): String {
    val value = raw?.trim().orEmpty()
    if (value.length !in 1..2048) return ""
    val uri = runCatching { java.net.URI(value) }.getOrNull() ?: return ""
    val host = uri.host?.lowercase(java.util.Locale.ROOT) ?: return ""
    if (uri.scheme != "https" || uri.rawUserInfo != null || uri.port !in setOf(-1, 443) ||
        host == "localhost" || host.endsWith(".localhost") || host.endsWith(".local") ||
        !host.contains('.') || host.matches(Regex("[0-9.]+"))) return ""
    return value
}
