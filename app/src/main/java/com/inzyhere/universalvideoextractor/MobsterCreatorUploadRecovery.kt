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
        val uri: Uri, val bytes: Long, val mime: String, val sha256: String) {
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
        .put("mime", entry.mime).put("sha256", entry.sha256).toString()

    private fun decode(owner: String, key: String, value: String): Entry {
        val data = JSONObject(value)
        val entry = Entry(data.getString("owner"), canonical(data.getString("uploadId")),
            canonical(data.getString("connectionId")), Uri.parse(data.getString("uri")),
            data.getLong("bytes"), data.getString("mime"), data.getString("sha256"))
        require(entry.owner == owner && entry.uploadId == key && entry.uri.scheme == "content" && entry.bytes > 0)
        entry.digest()
        return entry
    }

    suspend fun prepare(context: Context, owner: String, connectionId: String, uri: Uri,
                        bytes: Long, mime: String): Entry = withContext(Dispatchers.IO) {
        lock.withLock {
            requireOwner(owner)
            require(uri.scheme == "content" && bytes > 0)
            val resolver = context.contentResolver
            // Fail before contacting the backend if durable permission is unavailable.
            resolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            check(resolver.persistedUriPermissions.any { it.uri == uri && it.isReadPermission })
            val hash = MobsterCreatorMultipartUpload.fingerprint(context, owner, uri, bytes)
                .joinToString("") { "%02x".format(it.toInt() and 255) }
            requireOwner(owner)
            val existing = prefs(context, owner).all.mapNotNull { (id, value) ->
                runCatching { decode(owner, id, value as String) }.getOrNull()
            }.firstOrNull { it.connectionId == canonical(connectionId) && it.uri == uri &&
                it.bytes == bytes && it.mime == mime && it.sha256 == hash }
            if (existing != null) return@withLock existing
            val entry = Entry(owner, UUID.randomUUID().toString(), canonical(connectionId), uri, bytes, mime, hash)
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

    suspend fun resume(context: Context, owner: String, uploadId: String,
                       onProgress: (Float) -> Unit): JSONObject = withContext(Dispatchers.IO) {
        lock.withLock {
            requireOwner(owner)
            val id = canonical(uploadId)
            val record = prefs(context, owner).getString(id, null) ?: error("Upload recovery unavailable.")
            val entry = decode(owner, id, record)
            check(context.contentResolver.persistedUriPermissions.any { it.uri == entry.uri && it.isReadPermission }) {
                "Original media permission unavailable."
            }
            // Keep the journal even after private staging completes: publication is not confirmed.
            MobsterCreatorMultipartUpload.transfer(context, owner, entry.uri, entry.bytes, entry.mime,
                entry.connectionId, entry.uploadId, entry.digest(), onProgress)
        }
    }

    /** One user operation: resume transfer, then verify and publish.
     * Caller must obtain explicit rights attestation before starting.
     */
    suspend fun resumeAndPublish(context: Context, owner: String, uploadId: String,
                                 title: String, attested: Boolean,
                                 onProgress: (Float) -> Unit): JSONObject {
        require(attested && title.isNotBlank() && title.length <= 255)
        val entry = pending(context, owner).firstOrNull { it.uploadId == canonical(uploadId) }
            ?: error("Upload recovery unavailable.")
        val transferred = resume(context, owner, entry.uploadId, onProgress)
        check(transferred.optString("state") == "completed")
        requireOwner(owner)
        val result = MobsterSession.authenticated("POST", "/me/storage/uploads/${entry.uploadId}/publish",
            JSONObject().put("title", title.trim()).put("sha256", entry.sha256).put("attested", true),
            expectedId = owner)
        // Keep recovery journal until a final server outcome is confirmed.
        if (result.optString("state") == "rejected" || result.optString("publicationState") == "published") {
            withContext(Dispatchers.IO) {
                lock.withLock {
                    requireOwner(owner)
                    check(prefs(context, owner).edit().remove(entry.uploadId).commit())
                }
            }
        }
        return result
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
