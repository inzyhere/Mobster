package com.inzyhere.universalvideoextractor

/** Canonical upload types, mirrored by backend public_media_policy.py.
 * A provider's MIME/name is a selection hint, never server verification. */
internal object MobsterUploadFormats {
    val extensions = mapOf(
        "image/jpeg" to "jpg", "image/png" to "png", "image/gif" to "gif", "image/webp" to "webp",
        "video/mp4" to "mp4", "video/webm" to "webm", "video/x-matroska" to "mkv",
        "video/quicktime" to "mov", "video/mp2t" to "ts", "video/mpeg" to "mpg",
        "video/x-flv" to "flv", "video/x-msvideo" to "avi", "video/3gpp" to "3gp", "video/3gpp2" to "3g2",
        "audio/mpeg" to "mp3", "audio/mp3" to "mp3", "audio/flac" to "flac",
        "audio/ogg" to "ogg", "audio/mp4" to "m4a", "audio/aac" to "aac",
        "audio/wav" to "wav", "audio/amr" to "amr", "audio/amr-wb" to "awb"
    )
    private val byExtension = extensions.entries.associate { it.value to it.key } + mapOf(
        "jpeg" to "image/jpeg", "mp3" to "audio/mpeg", "m4v" to "video/mp4",
        "m4b" to "audio/mp4", "m4a" to "audio/mp4", "oga" to "audio/ogg",
        "opus" to "audio/ogg", "wave" to "audio/wav", "adts" to "audio/aac",
        "m2ts" to "video/mp2t", "mts" to "video/mp2t", "mpeg" to "video/mpeg"
    )
    private val aliases = mapOf(
        "audio/mp3" to "audio/mpeg", "audio/x-mp3" to "audio/mpeg", "audio/x-mpeg" to "audio/mpeg",
        "audio/x-flac" to "audio/flac", "audio/x-wav" to "audio/wav", "audio/wave" to "audio/wav",
        "audio/vnd.wave" to "audio/wav", "audio/x-m4a" to "audio/mp4", "audio/m4a" to "audio/mp4",
        "audio/x-aac" to "audio/aac", "audio/aacp" to "audio/aac", "audio/opus" to "audio/ogg",
        "video/x-m4v" to "video/mp4", "video/mkv" to "video/x-matroska",
        "video/x-quicktime" to "video/quicktime", "video/avi" to "video/x-msvideo", "video/mpg" to "video/mpeg"
    )
    fun resolve(declared: String?, name: String): String? {
        val raw = declared.orEmpty().substringBefore(';').trim().lowercase(java.util.Locale.ROOT)
        val ext = byExtension[name.substringAfterLast('.', "").lowercase(java.util.Locale.ROOT)]
        val canonical = aliases[raw] ?: raw
        return when {
            canonical in extensions -> canonical
            raw in setOf("", "application/octet-stream", "binary/octet-stream", "application/ogg", "application/x-matroska") -> ext
            else -> null
        }
    }
    fun accepts(type: String, filters: List<String>): Boolean =
        filters.isEmpty() || filters.any { it == type || it.endsWith("/*") && type.startsWith(it.dropLast(1)) }
}
