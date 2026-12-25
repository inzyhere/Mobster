package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest
import java.util.UUID

/** Device-local membership, independent of transient WorkManager task history.
 * Only titles, source fingerprints, original positions and published content URIs are kept.
 * Never infer membership of older files from a filename or completion timestamp. */
internal object MobsterOfflinePlaylistIndex {
    private const val PREFS = "mobster_offline_playlists_v1"
    private val lock = Any()
    data class Entry(val position: Int, val title: String, val selected: Boolean = false,
                     val uri: Uri? = null, val sourceFingerprint: String? = null,
                     val formatId: String? = null, val reusable: Boolean = false, val transferPosition: Int? = null)
    data class Group(val id: String, val title: String, val expectedCount: Int, val entries: List<Entry>,
                     val sourceFingerprint: String = "")
    data class PlaybackPlan(val groupId: String, val current: Entry, val upcoming: List<Entry>)

    private fun prefs(context: Context) = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    private fun validId(id: String) = runCatching { UUID.fromString(id).toString() == id }.getOrDefault(false)
    private fun hash(value: String): String = MessageDigest.getInstance("SHA-256")
        .digest(value.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }

    fun entryFingerprint(sourceId: String, url: String): String = hash(sourceId + "\u0000" + url)

    private fun read(raw: String): JSONObject = JSONObject(raw).also { require(it.getInt("version") == 1) }
    private fun readEntries(json: JSONObject): List<Entry> {
        val rows = json.getJSONArray("entries")
        return List(rows.length()) { index ->
            val row = rows.getJSONObject(index)
            Entry(row.getInt("position"), row.getString("title"), row.optBoolean("selected"),
                row.optString("uri").takeIf { it.isNotBlank() }?.let(Uri::parse),
                row.optString("entryFingerprint").takeIf { it.isNotBlank() },
                row.optString("formatId").takeIf { it.isNotBlank() }, row.optBoolean("reusable"),
                row.optInt("transferPosition", 0).takeIf { it > 0 })
        }.sortedBy { it.position }
    }

    /** Persist the source snapshot before any transfer is scheduled. */
    fun capture(context: Context, id: String, source: String, sourceId: String, title: String,
                expectedCount: Int, entries: List<Entry>, selected: Set<Int>) = synchronized(lock) {
        require(validId(id) && entries.isNotEmpty())
        require(entries.all { it.position > 0 } && entries.map { it.position }.distinct().size == entries.size)
        val prefs = prefs(context)
        val fingerprint = hash(Uri.parse(source).host.orEmpty().lowercase() + "\u0000" +
            sourceId.ifBlank { source })
        val previous = prefs.getString(id, null)?.let(::read)
        require(previous == null || previous.getString("sourceFingerprint") == fingerprint)
        val existing = previous?.let(::readEntries)?.associateBy { it.position }.orEmpty()
        // Keep only verified observed positions. Source changes are not silently rebound.
        require(existing.values.all { old -> entries.any {
            it.position == old.position && (
                (it.title == old.title && it.sourceFingerprint == old.sourceFingerprint) ||
                (old.uri == null && !old.selected && old.sourceFingerprint == null &&
                    old.title == "Unavailable source item"))
        } })
        val snapshot = entries.sortedBy { it.position }.map { entry ->
            val old = existing[entry.position]
            JSONObject().put("position", entry.position).put("title", entry.title)
                .put("selected", entry.position in selected || old?.selected == true)
                .apply {
                    old?.uri?.let { put("uri", it.toString()) }
                    entry.sourceFingerprint?.let { put("entryFingerprint", it) }
                    old?.formatId?.let { put("formatId", it) }
                    old?.reusable?.let { put("reusable", it) }
                    old?.transferPosition?.let { put("transferPosition", it) }
                }
        }
        val manifest = JSONObject().put("version", 1).put("sourceFingerprint", fingerprint)
            .put("title", title).put("expectedCount", maxOf(expectedCount, entries.maxOf { it.position }))
            .put("entries", JSONArray(snapshot))
        check(prefs.edit().putString(id, manifest.toString()).commit()) { "Could not save offline playlist order." }
    }

    /** Stable safe folder name generated from the captured group, not a remote path. */
    fun folderName(context: Context, groupId: String): String = synchronized(lock) {
        require(validId(groupId))
        val json = read(prefs(context).getString(groupId, null) ?: error("Missing playlist snapshot."))
        val name = json.getString("title").map {
            if (it.isISOControl() || it in "/\\:*?\"<>|") '_' else it
        }.joinToString("").take(48).trim(' ', '.').ifBlank { "Playlist" }
        "$name - ${groupId.take(8)}"
    }

    /** Android's document providers differ. Serialize folder creation and refuse ambiguous names;
     * never overwrite or silently adopt a differently named folder. */
    fun playlistFolder(context: Context, root: androidx.documentfile.provider.DocumentFile,
                       groupId: String): androidx.documentfile.provider.DocumentFile = synchronized(lock) {
        val name = folderName(context, groupId)
        val matches = root.listFiles().filter { it.name == name }
        if (matches.size > 1 || matches.firstOrNull()?.isDirectory == false)
            error("Playlist folder name conflicts with an existing file.")
        val directory = matches.singleOrNull() ?: root.createDirectory(name)
            ?: error("The selected storage provider could not create a playlist folder.")
        check(directory.isDirectory && directory.canWrite() && directory.name == name) {
            "Could not access the exact playlist folder."
        }
        directory
    }

    enum class TransferDecision { QUEUE, REUSED, ALREADY_SAVED, ALIAS_PENDING }

    fun prepareTransfer(context: Context, groupId: String, position: Int, formatId: String,
                        allowReuse: Boolean, aliasPosition: Int? = null): TransferDecision = synchronized(lock) {
        require(validId(groupId) && position > 0 && formatId.isNotBlank())
        val prefs = prefs(context)
        val group = read(prefs.getString(groupId, null) ?: error("Missing playlist snapshot"))
        val entries = group.getJSONArray("entries")
        val row = (0 until entries.length()).map { entries.getJSONObject(it) }
            .single { it.getInt("position") == position && it.optBoolean("selected") }
        val fingerprint = row.optString("entryFingerprint")
        val oldUri = row.optString("uri").takeIf { it.isNotBlank() }?.let(Uri::parse)
        if (oldUri != null && readableVideo(context, oldUri)) return@synchronized TransferDecision.ALREADY_SAVED
        fun save(decision: TransferDecision): TransferDecision {
            check(prefs.edit().putString(groupId, group.toString()).commit()) { "Could not store the selected playlist transfer." }
            return decision
        }
        row.put("formatId", formatId).put("reusable", allowReuse && fingerprint.isNotBlank())
        row.remove("transferPosition")
        row.remove("uri")
        if (allowReuse && fingerprint.isNotBlank()) {
            val existing = groups(context).asSequence().flatMap { it.entries.asSequence() }.firstOrNull {
                it.sourceFingerprint == fingerprint && it.formatId == formatId && it.reusable &&
                    it.uri?.let { uri -> readableVideo(context, uri) } == true
            }
            if (existing?.uri != null) {
                row.put("uri", existing.uri.toString())
                return@synchronized save(TransferDecision.REUSED)
            }
            if (aliasPosition != null && aliasPosition != position) {
                val master = (0 until entries.length()).map { entries.getJSONObject(it) }
                    .singleOrNull { it.getInt("position") == aliasPosition }
                if (master != null && master.optString("entryFingerprint") == fingerprint &&
                    master.optString("formatId") == formatId && master.optBoolean("reusable") &&
                    master.optInt("transferPosition", 0) == 0) {
                    row.put("transferPosition", aliasPosition)
                    return@synchronized save(TransferDecision.ALIAS_PENDING)
                }
            }
        }
        save(TransferDecision.QUEUE)
    }

    fun complete(context: Context, id: String, position: Int, uri: Uri) = synchronized(lock) {
        require(validId(id) && position > 0 && uri.scheme == "content")
        val prefs = prefs(context)
        val json = read(prefs.getString(id, null) ?: error("Missing playlist snapshot"))
        val entries = json.getJSONArray("entries")
        val row = (0 until entries.length()).map { entries.getJSONObject(it) }
            .single { it.getInt("position") == position && it.optBoolean("selected") }
        val oldUri = row.optString("uri").takeIf { it.isNotBlank() }?.let(Uri::parse)
        if (oldUri != null && oldUri != uri && runCatching {
            context.contentResolver.openFileDescriptor(oldUri, "r")?.use { it.statSize > 0L } == true
        }.getOrDefault(false)) return@synchronized
        row.put("uri", uri.toString())
        if (row.optBoolean("reusable") && row.optString("entryFingerprint").isNotBlank() &&
            row.optString("formatId").isNotBlank()) {
            (0 until entries.length()).map { entries.getJSONObject(it) }.filter { alias ->
                alias.optInt("transferPosition", 0) == position && alias.optBoolean("selected") &&
                    alias.optBoolean("reusable") && alias.optString("entryFingerprint") == row.optString("entryFingerprint") &&
                    alias.optString("formatId") == row.optString("formatId") && alias.optString("uri").isBlank()
            }.forEach { alias -> alias.put("uri", uri.toString()) }
        }
        check(prefs.edit().putString(id, json.toString()).commit()) { "Could not update playlist membership." }
    }

    /** Never group by filename. MediaStore Downloads and Files can identify the same row. */
    fun mediaKey(uri: Uri): String {
        val segments = uri.pathSegments
        return if (uri.authority == "media" && segments.size == 3 &&
            segments[1] in setOf("downloads", "file", "video", "audio") &&
            segments[2].toLongOrNull() != null) {
            "media:${segments[0]}:${segments[2]}"
        } else uri.toString()
    }

    fun recoverCompleted(context: Context, jobs: List<androidx.work.WorkInfo>) {
        jobs.asSequence().filter {
            it.state == androidx.work.WorkInfo.State.SUCCEEDED && it.outputData.getString("status") == "completed"
        }.forEach { work ->
            val data = work.outputData
            val groupId = data.getString(DownloadWorker.KEY_OFFLINE_PLAYLIST_ID) ?: return@forEach
            val position = data.getInt(DownloadWorker.KEY_OFFLINE_PLAYLIST_POSITION, 0)
            val uri = data.getString("uri")?.let(Uri::parse) ?: return@forEach
            if (!readableVideo(context, uri)) return@forEach
            val entry = groups(context).firstOrNull { it.id == groupId }?.entries?.firstOrNull { it.position == position }
                ?: return@forEach
            // A removed occurrence must stay removed. Crash recovery only fills entries whose transfer
            // was explicitly prepared and is still awaiting publication.
            if (entry.uri == null && entry.selected && entry.formatId == data.getString(DownloadWorker.KEY_FORMAT) &&
                entry.transferPosition == null && entry.reusable) {
                runCatching { complete(context, groupId, position, uri) }
            }
        }
    }

    fun progressKey(groupId: String, position: Int): String =
        LocalPlaybackProgressStore.key("offline-playlist|" + groupId + "|" + position, null)

    internal fun readableVideo(context: Context, uri: Uri): Boolean = runCatching {
        uri.scheme == "content" && context.contentResolver.getType(uri)?.let {
            it.startsWith("video/", true) || it == "application/x-matroska"
        } == true && context.contentResolver.openFileDescriptor(uri, "r")?.use {
            it.statSize != 0L
        } == true
    }.getOrDefault(false)

    /** Resolve the next playable occurrences from local state, never an HTTP URL or public recommendation. */
    fun playbackPlan(context: Context, groupId: String, position: Int, requested: Uri): PlaybackPlan? {
        val group = groups(context).firstOrNull { it.id == groupId } ?: return null
        val current = group.entries.firstOrNull { it.position == position } ?: return null
        val recorded = current.uri ?: return null
        if (mediaKey(recorded) != mediaKey(requested) ||
            !readableVideo(context, requested)) return null
        val next = group.entries.filter { entry ->
            entry.position > position && entry.uri?.let { readableVideo(context, it) } == true
        }
        return PlaybackPlan(groupId, current.copy(uri = requested), next)
    }

    /** Keep the most recently played occurrence separate from standalone file progress. */
    fun markPlayed(context: Context, groupId: String, position: Int) = synchronized(lock) {
        if (groups(context).any { group -> group.id == groupId && group.entries.any { it.position == position } })
            prefs(context).edit().putInt("resume_" + groupId, position).apply()
    }

    fun resumeEntry(context: Context, group: Group, availablePositions: Set<Int>): Entry? {
        val available = group.entries.filter { it.position in availablePositions && it.uri != null }.sortedBy { it.position }
        val first = available.firstOrNull() ?: return null
        val position = prefs(context).getInt("resume_" + group.id, 0)
        val previous = available.firstOrNull { it.position == position }
        if (previous != null && LocalPlaybackProgressStore.get(context, progressKey(group.id, position))?.completed != true)
            return previous
        return available.firstOrNull { it.position > position } ?: first
    }

    /** Unlink membership only. Even a single indexed reference does not establish exclusive ownership
     * of a physical file: a SAF document and MediaStore row may alias it. Never delete a file as a
     * side effect of removing playlist membership. Explicit standalone file deletion remains separate. */
    fun remove(context: Context, id: String, position: Int, displayedUri: Uri): Boolean = synchronized(lock) {
        if (!validId(id)) return@synchronized false
        val prefs = prefs(context)
        val json = prefs.getString(id, null)?.let(::read) ?: return@synchronized false
        val entries = json.getJSONArray("entries")
        val row = (0 until entries.length()).map { entries.getJSONObject(it) }
            .singleOrNull { it.getInt("position") == position } ?: return@synchronized false
        val recorded = row.optString("uri").takeIf { it.isNotBlank() }?.let(Uri::parse)
            ?: return@synchronized false
        if (mediaKey(recorded) != mediaKey(displayedUri)) return@synchronized false
        row.remove("uri")
        row.remove("formatId")
        row.remove("transferPosition")
        row.put("reusable", false)
        prefs.edit().putString(id, json.toString()).commit()
    }

    private data class PortableFile(val folderIdentity: String, val relativePath: String, val size: Long, val sha256: String)
    private fun portableName(name: String): Boolean = name.isNotBlank() && name !in setOf(".", "..") &&
        name.none { it == '/' || it == '\\' || it.isISOControl() }

    private fun payloadDigest(context: Context, uri: Uri): Pair<Long, String> {
        val digest = MessageDigest.getInstance("SHA-256")
        var bytes = 0L
        context.contentResolver.openInputStream(uri)?.buffered(128 * 1024)?.use { input ->
            val buffer = ByteArray(128 * 1024)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                digest.update(buffer, 0, count)
                bytes += count
            }
        } ?: error("Could not read a saved video.")
        check(bytes > 0L) { "A saved video is empty." }
        return bytes to digest.digest().joinToString("") { "%02x".format(it) }
    }

    private fun portableFile(context: Context, uri: Uri): PortableFile {
        val resolver = context.contentResolver
        val displayName = resolver.query(uri, arrayOf(android.provider.OpenableColumns.DISPLAY_NAME),
            null, null, null)?.use { cursor -> if (cursor.moveToFirst()) cursor.getString(0) else null }
            ?: error("Could not identify a saved video.")
        require(portableName(displayName)) { "A saved filename is not portable." }
        val folderIdentity = if (uri.authority == "media" && uri.pathSegments.size == 3) {
            val path = resolver.query(uri, arrayOf(android.provider.MediaStore.MediaColumns.RELATIVE_PATH),
                null, null, null)?.use { cursor -> if (cursor.moveToFirst()) cursor.getString(0) else null }
                ?: error("Could not identify the media folder.")
            "media|" + uri.pathSegments[0] + "|" + path
        } else if (uri.authority == "com.android.externalstorage.documents" &&
            android.provider.DocumentsContract.isTreeUri(uri)) {
            val tree = android.provider.DocumentsContract.getTreeDocumentId(uri)
            val document = android.provider.DocumentsContract.getDocumentId(uri)
            val parent = document.substringBeforeLast('/', document.substringBeforeLast(':', "") + ":")
            require(parent == tree || parent.startsWith(tree.trimEnd('/') + "/") ||
                (tree.endsWith(":") && parent.startsWith(tree))) {
                "A playlist file was moved outside its storage tree."
            }
            uri.authority + "|" + parent
        } else error("This storage provider cannot prove the relative playlist file path.")
        val (bytes, digest) = payloadDigest(context, uri)
        return PortableFile(folderIdentity, displayName, bytes, digest)
    }

    /** User-initiated export; no absolute paths, content URIs, credentials, or raw source URLs. */
    fun exportManifest(context: Context, groupId: String): String {
        val group = groups(context).firstOrNull { it.id == groupId } ?: error("Playlist not found.")
        val rows = JSONArray()
        val fileCache = mutableMapOf<String, PortableFile>()
        var folder: String? = null
        for (entry in group.entries) {
            val row = JSONObject().put("position", entry.position).put("title", entry.title)
            entry.sourceFingerprint?.let { row.put("sourceFingerprint", it) }
            entry.formatId?.let { row.put("formatId", it) }
            val uri = entry.uri
            if (uri != null && readableVideo(context, uri)) {
                val file = fileCache.getOrPut(mediaKey(uri)) { portableFile(context, uri) }
                require(folder == null || folder == file.folderIdentity) {
                    "Playlist files are in different folders. Export requires one shared media folder."
                }
                folder = file.folderIdentity
                row.put("relativePath", file.relativePath).put("sizeBytes", file.size)
                    .put("sha256", file.sha256).put("status", "available")
            } else row.put("status", "not_available")
            rows.put(row)
        }
        check(folder != null) { "No readable playlist videos to export." }
        return JSONObject().put("version", 1).put("playlistId", group.id)
            .put("sourceFingerprint", group.sourceFingerprint).put("title", group.title)
            .put("pathBase", "folder containing playlist assets")
            .put("expectedCount", group.expectedCount).put("entries", rows).toString(2)
    }

    data class RestoreResult(val restored: Int, val unavailable: Int)

    /** Read only the chosen small metadata file; a large or malformed file never reaches the index. */
    fun readManifest(context: Context, uri: Uri): String {
        val output = java.io.ByteArrayOutputStream()
        context.contentResolver.openInputStream(uri)?.use { input ->
            val buffer = ByteArray(16 * 1024)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                require(output.size() + count <= 4 * 1024 * 1024) { "Playlist manifest is too large." }
                output.write(buffer, 0, count)
            }
        } ?: error("Could not read playlist manifest.")
        return output.toString(Charsets.UTF_8.name())
    }

    /** Explicit reinstall recovery: the user chooses both manifest and containing folder. Verify exact
     * relative filenames, sizes and SHA-256 before binding. Never copy, rename or delete a media file. */
    fun importManifest(context: Context, raw: String, folderUri: Uri): RestoreResult {
        val input = JSONObject(raw)
        require(input.getInt("version") == 1 && input.getString("pathBase") == "folder containing playlist assets")
        val id = input.getString("playlistId")
        require(validId(id)) { "Invalid playlist identity." }
        require(!prefs(context).contains(id)) { "This playlist already exists on this device." }
        val sourceFingerprint = input.getString("sourceFingerprint")
        require(sourceFingerprint.matches(Regex("[a-f0-9]{64}"))) { "Invalid playlist source fingerprint." }
        val title = input.getString("title")
        require(title.length in 1..4096)
        val rows = input.getJSONArray("entries")
        require(rows.length() in 1..1000000)
        val expected = input.getInt("expectedCount")
        require(expected > 0 && expected <= 1000000)
        val folder = androidx.documentfile.provider.DocumentFile.fromTreeUri(context, folderUri)
            ?: error("Could not open the selected media folder.")
        require(folder.isDirectory && folder.canRead()) { "Media folder is unavailable." }
        val names = folder.listFiles().filter { it.isFile && it.name != null }.groupBy { it.name }
        val observed = mutableSetOf<Int>()
        val checked = mutableMapOf<String, Pair<Uri, Pair<Long, String>>?>()
        val output = JSONArray()
        var restored = 0
        for (index in 0 until rows.length()) {
            val row = rows.getJSONObject(index)
            val position = row.getInt("position")
            require(position in 1..expected && observed.add(position)) { "Manifest positions are ambiguous." }
            val entryTitle = row.getString("title")
            require(entryTitle.length in 1..4096)
            val entry = JSONObject().put("position", position).put("title", entryTitle)
                .put("selected", true).put("reusable", false) // A portable document does not prove public request scope.
            row.optString("sourceFingerprint").takeIf { it.matches(Regex("[a-f0-9]{64}")) }
                ?.let { entry.put("entryFingerprint", it) }
            row.optString("formatId").takeIf { it.length in 1..256 }?.let { entry.put("formatId", it) }
            when (row.getString("status")) {
                "not_available" -> Unit
                "available" -> {
                    val path = row.getString("relativePath")
                    val size = row.getLong("sizeBytes")
                    val sha = row.getString("sha256")
                    require(portableName(path) && size > 0 && sha.matches(Regex("[a-f0-9]{64}"))) {
                        "Invalid relative path or file identity."
                    }
                    val match = if (checked.containsKey(path)) checked[path] else {
                        val candidate = names[path]?.singleOrNull()?.uri
                        val found = candidate?.takeIf { readableVideo(context, it) }?.let {
                            runCatching { it to payloadDigest(context, it) }.getOrNull()
                        }
                        checked[path] = found
                        found
                    }
                    // Missing, duplicate-name, unreadable and hash-mismatched files stay missing.
                    if (match != null && match.second == (size to sha)) {
                        entry.put("uri", match.first.toString())
                        restored++
                    }
                }
                else -> error("Unrecognized manifest entry status.")
            }
            output.put(entry)
        }
        require(restored > 0) { "No files in the selected folder match this playlist manifest." }
        val manifest = JSONObject().put("version", 1).put("sourceFingerprint", sourceFingerprint)
            .put("title", title).put("expectedCount", expected).put("entries", output)
        synchronized(lock) {
            val prefs = prefs(context)
            require(!prefs.contains(id)) { "This playlist already exists on this device." }
            check(prefs.edit().putString(id, manifest.toString()).commit()) { "Could not restore playlist." }
        }
        return RestoreResult(restored, output.length() - restored)
    }

    fun groups(context: Context): List<Group> = synchronized(lock) {
        prefs(context).all.entries.mapNotNull { (id, raw) ->
            if (!validId(id) || raw !is String) return@mapNotNull null
            runCatching {
                val json = read(raw)
                Group(id, json.getString("title"), json.getInt("expectedCount"), readEntries(json),
                    json.optString("sourceFingerprint"))
            }.getOrNull()
        }.sortedWith(compareBy<Group> { it.title.lowercase() }.thenBy { it.id })
    }
}
