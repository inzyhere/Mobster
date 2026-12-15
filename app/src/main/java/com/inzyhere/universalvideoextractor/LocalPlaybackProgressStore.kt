package com.inzyhere.universalvideoextractor

import android.content.Context
import org.json.JSONObject
import java.security.MessageDigest

/**
 * Device-local resume state. This is deliberately independent of account history:
 * playback must resume offline and must not require a Mobster sign-in.
 */
internal object LocalPlaybackProgressStore {
    data class Progress(
        val positionMs: Long,
        val durationMs: Long,
        val updatedAtMs: Long,
        val completed: Boolean
    ) {
        fun resumePositionMs(): Long? = positionMs.takeIf {
            !completed && it > 0L && (durationMs <= 0L || it < durationMs)
        }
    }

    private const val PREFS = "mobster_local_playback_progress"
    private const val MAX_ENTRIES = 500
    private val lock = Any()

    fun key(sourceUrl: String, contentContext: CatalogContentContext?): String {
        val identity = contentContext?.takeIf { it.isValid() }?.let {
            "catalog|" + it.addonManifestUrl + "|" + it.metaId + "|" + it.streamVideoId
        } ?: "url|" + sourceUrl
        val digest = MessageDigest.getInstance("SHA-256")
            .digest(identity.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
        return "p_" + digest
    }

    fun get(context: Context, key: String): Progress? {
        if (!key.matches(Regex("p_[a-f0-9]{64}"))) return null
        val raw = context.applicationContext
            .getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(key, null) ?: return null
        return runCatching {
            val json = JSONObject(raw)
            Progress(
                positionMs = json.optLong("position_ms").coerceAtLeast(0L),
                durationMs = json.optLong("duration_ms").coerceAtLeast(0L),
                updatedAtMs = json.optLong("updated_at_ms").coerceAtLeast(0L),
                completed = json.optBoolean("completed", false)
            )
        }.getOrNull()
    }

    fun save(
        context: Context,
        key: String,
        positionMs: Long,
        durationMs: Long,
        completed: Boolean = false
    ) {
        if (!key.matches(Regex("p_[a-f0-9]{64}"))) return
        val now = System.currentTimeMillis()
        val safeDuration = durationMs.coerceAtLeast(0L)
        val safePosition = if (completed) 0L else positionMs.coerceAtLeast(0L)
            .coerceAtMost(if (safeDuration > 0L) safeDuration else Long.MAX_VALUE)
        val value = JSONObject()
            .put("position_ms", safePosition)
            .put("duration_ms", safeDuration)
            .put("updated_at_ms", now)
            .put("completed", completed)
        val prefs = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        synchronized(lock) {
            prefs.edit().putString(key, value.toString()).apply()
            val keys = prefs.all.keys.filter { it.matches(Regex("p_[a-f0-9]{64}")) }
            if (keys.size > MAX_ENTRIES) {
                val oldest = keys.mapNotNull { storedKey ->
                    val timestamp = runCatching {
                        JSONObject(prefs.getString(storedKey, null).orEmpty())
                            .optLong("updated_at_ms")
                    }.getOrNull()
                    timestamp?.let { storedKey to it }
                }.sortedBy { it.second }
                prefs.edit().apply {
                    oldest.take(keys.size - MAX_ENTRIES).forEach { remove(it.first) }
                }.apply()
            }
        }
    }

    fun clear(context: Context, key: String) {
        if (!key.matches(Regex("p_[a-f0-9]{64}"))) return
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit().remove(key).apply()
    }
}
