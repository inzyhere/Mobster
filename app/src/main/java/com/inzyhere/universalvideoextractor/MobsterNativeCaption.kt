package com.inzyhere.universalvideoextractor

import android.net.Uri
import android.util.Base64
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import java.util.Locale
import org.json.JSONObject

/** Native-only, bounded inline caption data. No files, bearer headers or third-party requests. */
internal object MobsterNativeCaption {
    private const val MAX_BYTES = 262144

    fun configuration(payload: JSONObject, reference: String): MediaItem.SubtitleConfiguration? {
        if (!MobsterCommunityMedia.isReference(reference)) return null
        val track = payload.optJSONObject("native_caption") ?: return null
        if (track.optString("format") != "vtt" || !track.optBoolean("automatic")) return null
        val language = track.optString("language")
        if (!language.matches(Regex("[a-z]{2,3}"))) return null
        val text = track.optString("text")
        if (text.length > MAX_BYTES || !text.startsWith("WEBVTT\n\n")) return null
        val bytes = text.toByteArray(Charsets.UTF_8)
        if (bytes.size !in 1..MAX_BYTES) return null
        val locale = Locale.forLanguageTag(language)
        val label = locale.getDisplayLanguage(locale).ifBlank { language } + " (auto-generated)"
        val uri = Uri.parse("data:text/vtt;base64," + Base64.encodeToString(bytes, Base64.NO_WRAP))
        return MediaItem.SubtitleConfiguration.Builder(uri)
            .setMimeType(MimeTypes.TEXT_VTT)
            .setLanguage(language)
            .setLabel(label)
            .setRoleFlags(C.ROLE_FLAG_SUBTITLE)
            .setSelectionFlags(C.SELECTION_FLAG_DEFAULT)
            .build()
    }
}
