package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import java.io.File

/**
 * Carries sanitized page/request context into extraction and playback.
 * Cookies may be forwarded only in-memory for the current browser extraction request;
 * they are stripped from persisted download metadata and are never cloud-synced.
 * Authorization, proxy credentials and arbitrary headers are never forwarded.
 */
object MediaRequestHeaders {
    private val canonicalNames = mapOf(
        "user-agent" to "User-Agent",
        "referer" to "Referer",
        "origin" to "Origin",
        "accept" to "Accept",
        "accept-language" to "Accept-Language",
        "cookie" to "Cookie"
    )

    fun fromMap(
        headers: Map<String, String>,
        fallbackReferer: String? = null,
        fallbackUserAgent: String? = null
    ): String {
        val safe = JSONObject()
        headers.forEach { (rawName, rawValue) ->
            val canonical = canonicalNames[rawName.trim().lowercase()] ?: return@forEach
            putSafe(safe, canonical, rawValue)
        }
        if (!safe.has("Referer")) {
            fallbackReferer?.takeIf(::isHttpUrl)?.let { putSafe(safe, "Referer", it) }
        }
        if (!safe.has("User-Agent")) {
            fallbackUserAgent?.let { putSafe(safe, "User-Agent", it) }
        }
        return if (safe.length() == 0) "" else safe.toString()
    }

    fun sanitizeJson(
        raw: String?,
        fallbackReferer: String? = null,
        fallbackUserAgent: String? = null
    ): String {
        if (raw.isNullOrBlank()) {
            return fromMap(emptyMap(), fallbackReferer, fallbackUserAgent)
        }
        val parsed = runCatching { JSONObject(raw) }.getOrNull()
            ?: return fromMap(emptyMap(), fallbackReferer, fallbackUserAgent)
        val headers = linkedMapOf<String, String>()
        val keys = parsed.keys()
        while (keys.hasNext()) {
            val key = keys.next()
            // Never persist browser cookies in WorkManager input, job metadata or files.
            if (key.equals("cookie", ignoreCase = true)) continue
            val value = parsed.optString(key, "")
            headers[key] = value
        }
        return fromMap(headers, fallbackReferer, fallbackUserAgent)
    }

    /**
     * Persist sanitized headers beside a queued job so pause/resume can reuse them.
     * Returns null when there is no safe request context to persist.
     */
    fun persist(jobDirectory: File, rawJson: String?): String? {
        val sanitized = sanitizeJson(rawJson)
        if (sanitized.isBlank() || sanitized == "{}") return null
        return runCatching {
            if (!jobDirectory.exists() && !jobDirectory.mkdirs()) {
                throw IllegalStateException("Could not create download job directory.")
            }
            val target = File(jobDirectory, "request_headers.json")
            val temporary = File(jobDirectory, "request_headers.json.tmp")
            temporary.writeText(sanitized, Charsets.UTF_8)
            if (!temporary.renameTo(target)) {
                target.writeText(sanitized, Charsets.UTF_8)
                temporary.delete()
            }
            target.absolutePath
        }.getOrNull()
    }

    private fun putSafe(target: JSONObject, name: String, rawValue: String?) {
        val value = rawValue?.trim().orEmpty()
        if (value.isBlank() || value.length > 4096) return
        if (value.contains('\r') || value.contains('\n')) return
        target.put(name, value)
    }

    private fun isHttpUrl(value: String): Boolean {
        val uri = runCatching { java.net.URI(value) }.getOrNull() ?: return false
        return (uri.scheme.equals("https", true) || uri.scheme.equals("http", true)) &&
            !uri.host.isNullOrBlank()
    }
}
