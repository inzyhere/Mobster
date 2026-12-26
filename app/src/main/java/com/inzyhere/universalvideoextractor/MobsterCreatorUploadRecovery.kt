package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.util.UUID

/**
 * Durable, account-isolated recovery journal. Stores only the source URI,
 * fingerprint and upload identifiers, never provider credentials or signed URLs.
 * Caller supplies an OpenDocument URI with a persistable read grant.
 */
internal object MobsterCreatorUploadRecovery {
    private val lock = Mutex()
    internal data class Entry(val owner: String, val uploadId: String, val connectionId: String,
        val uri: Uri, val bytes: Long, val mime: String, val sha256: String,
        val title: String, val attested: Boolean, val paused: Boolean = false, val terabox: Boolean = false, val customPoster: String? = null) {
        fun digest(): ByteArray {
            require(sha256.matches(Regex("[0-9a-f]{64}")))
            return ByteArray(32) { sha256.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
        }
    }

    private fun canonical(id: String): String = UUID.fromString(id).toString()
    private fun requireOwner(owner: String) {
        check(canonical(owner) == owner && MobsterSession.accountId.value == owner)
    }
    private fun prefs(context: Context, owner: String) =
        context.getSharedPreferences("mobster_creator_uploads_" + canonical(owner), Context.MODE_PRIVATE)

    private fun encode(entry: Entry) = JSONObject().put("owner", entry.owner)
        .put("uploadId", entry.uploadId).put("connectionId", entry.connectionId)
        .put("uri", entry.uri.toString()).put("bytes", entry.bytes)
        .put("mime", entry.mime).put("sha256", entry.sha256)
        .put("title", entry.title).put("attested", entry.attested).put("paused", entry.paused).put("terabox", entry.terabox).put("customPoster", entry.customPoster).toString()

    private fun decode(owner: String, key: String, value: String): Entry {
        val data = JSONObject(value)
        val entry = Entry(data.getString("owner"), canonical(data.getString("uploadId")),
            canonical(data.getString("connectionId")), Uri.parse(data.getString("uri")),
            data.getLong("bytes"), data.getString("mime"), data.getString("sha256"),
            data.optString("title"), data.optBoolean("attested", false), data.optBoolean("paused", true), data.optBoolean("terabox"), data.optString("customPoster").takeIf { !data.isNull("customPoster") && it.isNotBlank() })
        require(entry.owner == owner && entry.uploadId == key && entry.uri.scheme == "content" && entry.bytes > 0)
        entry.digest()
        return entry
    }

    suspend fun prepare(context: Context, owner: String, connectionId: String, uri: Uri,
                        bytes: Long, mime: String, title: String, attested: Boolean, terabox: Boolean = false, customPoster: ByteArray? = null, stableUploadId: String? = null, shouldContinue: () -> Boolean = { true }): Entry = withContext(Dispatchers.IO) {
        lock.withLock {
            requireOwner(owner)
            require(uri.scheme == "content" && bytes > 0 && attested && title.isNotBlank() && title.length <= 255)
            require(customPoster == null || mime.startsWith("video/") || mime.startsWith("audio/"))
            check(shouldContinue())
            val poster = MobsterUploadPoster.encoded(customPoster)
            val stable = stableUploadId?.let(::canonical)
            if (stable != null) {
                prefs(context,owner).getString(stable,null)?.let { raw ->
                    val prior = decode(owner,stable,raw)
                    require(prior.connectionId == canonical(connectionId) && prior.uri == uri &&
                        prior.bytes == bytes && prior.mime == mime && prior.title == title.trim() &&
                        prior.attested && prior.terabox == terabox && prior.customPoster == poster) {
                        "Original upload source changed."
                    }
                    return@withLock prior
                }
            }
            val resolver = context.contentResolver
            // Fail before contacting the backend if durable permission is unavailable.
            if (resolver.persistedUriPermissions.none { it.uri == uri && it.isReadPermission })
                resolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            check(resolver.persistedUriPermissions.any { it.uri == uri && it.isReadPermission })
            val hash = MobsterCreatorMultipartUpload.fingerprint(context, owner, uri, bytes, shouldContinue)
                .joinToString("") { "%02x".format(it.toInt() and 255) }
            requireOwner(owner)
            val existing = prefs(context, owner).all.mapNotNull { (id, value) ->
                runCatching { decode(owner, id, value as String) }.getOrNull()
            }.firstOrNull { stable == null && it.connectionId == canonical(connectionId) && it.uri == uri &&
                it.bytes == bytes && it.mime == mime && it.sha256 == hash && it.title == title.trim() && it.attested && it.customPoster == poster }
            if (existing != null) return@withLock existing
            val entry = Entry(owner, stable ?: UUID.randomUUID().toString(), canonical(connectionId), uri, bytes, mime, hash, title.trim(), true, terabox = terabox, customPoster = poster)
            check(prefs(context, owner).edit().putString(entry.uploadId, encode(entry)).commit()) {
                "Could not save upload recovery."
            }
            entry
        }
    }

    suspend fun pending(context: Context, owner: String): List<Entry> = withContext(Dispatchers.IO) {
        lock.withLock {
            requireOwner(owner)
            prefs(context, owner).all.mapNotNull { (id, value) ->
                runCatching { decode(owner, id, value as String) }.getOrNull()
            }
        }
    }

    suspend fun setPaused(context: Context, owner: String, uploadId: String, paused: Boolean) =
        withContext(Dispatchers.IO) {
            lock.withLock {
                requireOwner(owner)
                val id = canonical(uploadId)
                val record = prefs(context, owner).getString(id, null) ?: return@withLock
                val entry = decode(owner, id, record)
                check(prefs(context, owner).edit().putString(id, encode(entry.copy(paused = paused))).commit())
            }
        }

    /** Resume and publish as a single serialized operation using the saved consent. */
    suspend fun resumeAndPublish(context: Context, owner: String, uploadId: String,
                                 shouldContinue: () -> Boolean = { true },
                                 onProgress: (Float) -> Unit, retainRecovery: Boolean = false): JSONObject = withContext(Dispatchers.IO) {
        lock.withLock {
            requireOwner(owner)
            check(shouldContinue())
            val id = canonical(uploadId)
            val record = prefs(context, owner).getString(id, null) ?: error("Upload recovery unavailable.")
            val entry = decode(owner, id, record)
            require(entry.attested && entry.title.isNotBlank() && entry.title.length <= 255)
            check(prefs(context, owner).edit().putString(id, encode(entry.copy(paused = false))).commit())
            // Replay completed server sessions without requiring the original URI.
            val known = try {
                MobsterSession.authenticated("GET", "/me/storage/uploads/$id", expectedId = owner, requestGuard = shouldContinue)
            } catch (failure: AccountError) {
                if (failure.status != 400 && failure.status != 404) throw failure
                null
            }
            if (known?.optString("state") != "completed") {
                check(context.contentResolver.persistedUriPermissions.any { it.uri == entry.uri && it.isReadPermission }) {
                    "Original media permission unavailable."
                }
                val transferred = MobsterCreatorMultipartUpload.transfer(context, owner, entry.uri, entry.bytes, entry.mime,
                    entry.connectionId, entry.uploadId, entry.digest(), entry.terabox, shouldContinue, onProgress)
                check(transferred.optString("state") == "completed")
            }
            requireOwner(owner)
            check(shouldContinue())
            val result = MobsterSession.authenticated("POST", "/me/storage/uploads/$id/publish",
                JSONObject().put("title", entry.title).put("sha256", entry.sha256).put("attested", true)
                    .withVideoMetadata(context, entry.uri, entry.mime)
                    .apply { entry.customPoster?.let { put("customThumbnail", it) } },
                expectedId = owner, requestGuard = shouldContinue)
            if (!retainRecovery && (result.optString("state") == "rejected" || result.optString("publicationState") == "published")) {
                requireOwner(owner)
                check(prefs(context, owner).edit().remove(id).commit())
            }
            result
        }
    }

    suspend fun discardCompleted(context: Context, owner: String, uploadId: String) = withContext(Dispatchers.IO) {
        lock.withLock {
            requireOwner(owner)
            check(prefs(context,owner).edit().remove(canonical(uploadId)).commit())
        }
    }

    suspend fun cancel(context: Context, owner: String, uploadId: String): JSONObject =
        withContext(Dispatchers.IO) {
            lock.withLock {
                requireOwner(owner)
                val id = canonical(uploadId)
                val record = prefs(context, owner).getString(id, null) ?: error("Upload recovery unavailable.")
                decode(owner, id, record)
                val result = MobsterCreatorMultipartUpload.abort(owner, id)
                requireOwner(owner)
                if (result.optString("state") == "aborted") {
                    check(prefs(context, owner).edit().remove(id).commit())
                }
                // URI grant may be shared with another upload or app feature; do not revoke here.
                result
            }
        }
}
