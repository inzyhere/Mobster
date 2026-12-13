package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import org.json.JSONObject
import java.security.MessageDigest

/** Index explicitly completed audio downloads, not temporary stream grants. */
internal object MobsterOfflineAudioIndex {
    private const val PREFS = "mobster_offline_audio_v1"
    private const val MAX_ROWS = 2000
    private val lock = Any()

    private fun key(source: String, owner: String?): String =
        MessageDigest.getInstance("SHA-256")
            .digest(((owner ?: "device") + "\u0000" + source).toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }

    private fun scopeAllowed(source: String, owner: String?): Boolean {
        if (MobsterMusicFeedApi.contentId(source) != null)
            return owner != null && MobsterSession.accountId.value == owner
        return owner == null && MobsterPlaybackRouter.route(source) !is MobsterPlaybackRouter.Route.OfficialPlayer &&
            MobsterPlaybackRouter.route(source) !is MobsterPlaybackRouter.Route.Invalid
    }

    private fun readableAudio(context: Context, uri: Uri): Boolean = runCatching {
        uri.scheme == "content" && uri.authority == "media" &&
            context.contentResolver.getType(uri)?.startsWith("audio/", true) == true &&
            context.contentResolver.openFileDescriptor(uri, "r")?.use { it.statSize > 0L } == true
    }.getOrDefault(false)

    fun record(context: Context, source: String, uri: Uri, owner: String? = null) {
        if (!scopeAllowed(source, owner) || !readableAudio(context, uri)) return
        synchronized(lock) {
            val prefs = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            val editor = prefs.edit().putString(key(source, owner),
                JSONObject().put("uri", uri.toString()).put("savedAt", System.currentTimeMillis()).toString())
            val excess = (prefs.all.size + (if (prefs.contains(key(source, owner))) 0 else 1) - MAX_ROWS).coerceAtLeast(0)
            if (excess > 0) prefs.all.entries.sortedBy {
                runCatching { JSONObject(it.value as String).optLong("savedAt") }.getOrDefault(0)
            }.take(excess).forEach { editor.remove(it.key) }
            editor.apply()
        }
    }

    /** Recover older completed jobs while WorkManager still retains their output.
     * Run on IO; only verified audio files may enter the index.
     */
    fun backfill(context: Context, owner: String?): Boolean {
        val jobs = runCatching {
            androidx.work.WorkManager.getInstance(context.applicationContext)
                .getWorkInfosByTag(DownloadWorker.TAG)
                .get(3, java.util.concurrent.TimeUnit.SECONDS)
        }.getOrElse { return false }
        if (MobsterSession.accountId.value != owner) return false
        jobs.asSequence().filter { it.state == androidx.work.WorkInfo.State.SUCCEEDED }
            .map { it.outputData }
            .filter { it.getString("status") == "completed" &&
                !it.getBoolean(DownloadWorker.KEY_PLAYLIST_MODE, false) }
            .take(MAX_ROWS).forEach { data ->
                val source = data.getString(DownloadWorker.KEY_URL) ?: return@forEach
                val recordedOwner = data.getString(DownloadWorker.KEY_NATIVE_OWNER)
                if (recordedOwner != null && recordedOwner != owner) return@forEach
                val uri = data.getString("uri")?.let(Uri::parse) ?: return@forEach
                if (find(context, source, recordedOwner) == null)
                    record(context, source, uri, recordedOwner)
            }
        return MobsterSession.accountId.value == owner
    }

    fun find(context: Context, source: String, owner: String?): Uri? {
        val scope = if (MobsterMusicFeedApi.contentId(source) != null) owner else null
        if (!scopeAllowed(source, scope)) return null
        val prefs = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val id = key(source, scope)
        val value = prefs.getString(id, null) ?: return null
        val uri = runCatching { Uri.parse(JSONObject(value).getString("uri")) }.getOrNull()
        if (uri != null && readableAudio(context, uri)) return uri
        synchronized(lock) {
            if (prefs.getString(id, null) == value) prefs.edit().remove(id).apply()
        }
        return null
    }
}
