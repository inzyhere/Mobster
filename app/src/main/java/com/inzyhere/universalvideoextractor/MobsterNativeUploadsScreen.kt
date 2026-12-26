package com.inzyhere.universalvideoextractor

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.background
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.selection.toggleable
import androidx.compose.ui.Alignment
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import android.graphics.Bitmap
import android.media.MediaMetadataRetriever
import android.text.format.Formatter
import coil.compose.AsyncImage
import coil.request.CachePolicy
import coil.request.ImageRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.UUID

private data class UploadDraft(
    val file: MobsterNativeUpload.Selection,
    val title: String = file.name.substringBeforeLast(".").take(255).ifBlank { "Media" },
    val poster: ByteArray? = null
)

@Composable
internal fun MobsterNativeUploadsScreen(owner: String, onBack: () -> Unit,
                                      createMode: MobsterCreateMode? = null) {
    var showCreatorStorage by remember(owner) { mutableStateOf(false) }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var rows by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var drafts by remember(owner) { mutableStateOf<List<UploadDraft>>(emptyList()) }
    var activeKey by remember(owner) { mutableStateOf<String?>(null) }
    val selectedDraft = drafts.firstOrNull { it.file.key == activeKey } ?: drafts.firstOrNull()
    val selected = selectedDraft?.file
    fun updateDraft(key: String, change: (UploadDraft) -> UploadDraft) {
        drafts = drafts.map { if (it.file.key == key) change(it) else it }
    }
    var busy by remember(owner) { mutableStateOf(true) }
    var uploading by remember(owner) { mutableStateOf(false) }
    var maxUploadBytes by remember(owner) { mutableLongStateOf(0L) }
    var creatorChoices by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var platformLimit by remember(owner) { mutableLongStateOf(0L) }
    var selectedConnection by remember(owner) { mutableStateOf<String?>(null) }
    var storageChosen by remember(owner) { mutableStateOf(false) }
    var recoveryEntries by remember(owner) { mutableStateOf<List<MobsterCreatorUploadRecovery.Entry>>(emptyList()) }
    var activeRecovery by remember(owner) { mutableStateOf<String?>(null) }
    var recoveryAttempted by remember(owner) { mutableStateOf(false) }
    var progress by remember(owner) { mutableFloatStateOf(0f) }
    var message by remember(owner) { mutableStateOf("") }
    var loaded by remember(owner) { mutableStateOf(false) }
    var job by remember(owner) { mutableStateOf<Job?>(null) }
    var declaration by remember(owner) { mutableStateOf<String?>(null) }
    var publish by remember(owner) { mutableStateOf<String?>(null) }
    var withdrawAsset by remember(owner) { mutableStateOf<String?>(null) }
    var offlineAsset by remember(owner) { mutableStateOf<String?>(null) }
    var rights by remember(owner) { mutableStateOf("owns") }
    var attested by remember(owner) { mutableStateOf(false) }
    var detail by remember(owner) { mutableStateOf("") }
    val keys = remember(owner) { mutableMapOf<String,String>() }
    val publishPrefs = remember(owner) { context.getSharedPreferences("mobster_auto_publish_" + owner, android.content.Context.MODE_PRIVATE) }
    var autoPublishIds by remember(owner) { mutableStateOf(publishPrefs.getStringSet("asset_ids", emptySet()).orEmpty().toSet()) }
    var newUploadAttested by remember(owner) { mutableStateOf(false) }
    val uploadTitle = selectedDraft?.title.orEmpty()
    val customPoster = selectedDraft?.poster
    var posterLoading by remember(owner) { mutableStateOf(false) }
    fun validTitle(title: String) = title.trim().let { it.isNotEmpty() && it.length <= 255 && it.none { c -> c.code < 32 } }
    val posterPicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        val key = selected?.key
        if (uri != null && key != null) scope.launch {
            posterLoading = true
            try {
                val jpeg = MobsterUploadPoster.fromUri(context, uri)
                if (MobsterSession.accountId.value == owner && drafts.any { it.file.key == key }) {
                    updateDraft(key) { it.copy(poster = jpeg) }
                    newUploadAttested = false
                    message = ""
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { message = "Could not prepare this thumbnail. Choose a different photo." }
            finally { posterLoading = false }
        }
    }
    fun setAutoPublish(ids: Set<String>) {
        autoPublishIds = ids
        publishPrefs.edit().putStringSet("asset_ids", ids).apply()
    }
    fun eligibleAsset(asset: JSONObject): Boolean =
        asset.optString("mediaType") in setOf("image", "video", "audio") &&
            asset.optString("uploadState") == "verified"
    fun canPublish(asset: JSONObject): Boolean = eligibleAsset(asset) &&
        asset.optString("publicationState") == "draft" &&
        asset.optString("rightsState") == "cleared" &&
        asset.optString("moderationState") == "approved" &&
        asset.optString("safetyState") in setOf("clean","unscanned") &&
        asset.optString("availabilityState") == "available"
    fun storageLabel(choice: JSONObject?) = when (choice?.optString("provider")) {
        "terabox" -> "TeraBox"
        "backblaze_b2" -> "Backblaze B2"
        else -> "Cloud storage"
    }
    fun assetId(asset: JSONObject): String? = asset.optString("contentId")
        .takeIf { !asset.isNull("contentId") && it.isNotBlank() }


    suspend fun load() {
        maxUploadBytes = 0L
        platformLimit = 0L
        creatorChoices = emptyList()
        recoveryEntries = MobsterCreatorUploadRecovery.pending(context, owner)
        try {
            val policy = MobsterSession.authenticated("GET", "/me/uploads/policy", expectedId = owner)
            if (MobsterSession.accountId.value == owner) {
                platformLimit = if (policy.optBoolean("uploadAvailable")) policy.optLong("maxUploadBytes").coerceAtLeast(0L) else 0L
                val choices = policy.optJSONArray("creatorConnections")
                creatorChoices = if (choices == null) emptyList() else
                    (0 until choices.length()).map { choices.getJSONObject(it) }
                if (!storageChosen && selectedConnection == null && selected == null) {
                    selectedConnection = creatorChoices.firstOrNull { it.optLong("maxUploadBytes") > 0L }
                        ?.optString("connectionId")
                }
                val destination = selectedConnection
                maxUploadBytes = if (destination == null) platformLimit else
                    creatorChoices.firstOrNull { it.optString("connectionId") == destination }
                        ?.optLong("maxUploadBytes")?.coerceAtLeast(0L) ?: 0L
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { /* Keep upload disabled if the server policy is unavailable. */ }
        val result = MobsterSession.authenticated("GET", "/me/uploads?limit=100", expectedId = owner)
        val array = result.getJSONArray("items")
        if (MobsterSession.accountId.value == owner) {
            rows = List(array.length()) { array.getJSONObject(it) }
            loaded = true
        }
    }
    fun runOperation(action: suspend () -> Unit) {
        if (busy || MobsterSession.accountId.value != owner) return
        busy = true
        message = ""
        job = scope.launch {
            try { action() }
            catch (cancelled: CancellationException) {
                if (MobsterSession.accountId.value == owner) message = "Operation cancelled. Refresh to check server status."
                throw cancelled
            } catch (failure: AccountError) {
                message = if (failure.status == 503) "Storage unavailable. Upload not published."
                    else "Could not confirm the operation. Refresh or retry."
            } catch (_: Exception) { message = "Could not confirm the operation. Refresh or retry." }
            finally {
                if(uploading && MobsterSession.accountId.value==owner)
                    MobsterUploadNotice.publish(context,owner,null,message.ifBlank { "Check upload status in Mobster." },complete=true)
                busy = false; uploading = false; activeRecovery = null
            }
        }
    }

    LaunchedEffect(owner,uploading,(progress*100).toInt()) {
        if(uploading) MobsterUploadNotice.publish(context,owner,progress,
            if(progress>=1f) "Verifying publication…" else "Uploading "+(progress*100).toInt().coerceIn(0,99)+"%")
    }

    LaunchedEffect(owner) {
        try { load() }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { message = "Could not load uploads." }
        finally { busy = false }
    }

    suspend fun runCreator(entry: MobsterCreatorUploadRecovery.Entry, refresh: Boolean = true,
                           onProgress: (Float) -> Unit = { progress = it }): JSONObject {
        activeRecovery = entry.uploadId
        uploading = true
        progress = 0f
        val result = try {
            val result = MobsterCreatorUploadRecovery.resumeAndPublish(context, owner, entry.uploadId, onProgress)
            if (result.optString("publicationState") == "published") MobsterHomePublication.published()
            message = when {
                result.optString("publicationState") == "published" -> "Published."
                result.optString("state") == "rejected" -> "Upload rejected."
                else -> "Publication was not confirmed."
            }
            result
        } finally {
            recoveryEntries = MobsterCreatorUploadRecovery.pending(context, owner)
        }
        activeRecovery = null
        if (refresh) {
            if (result.optString("publicationState") == "published") {
                drafts = drafts.filterNot { it.file.uri == entry.uri && it.file.bytes == entry.bytes &&
                    it.file.mime == entry.mime && it.title.trim() == entry.title &&
                    MobsterUploadPoster.encoded(it.poster) == entry.customPoster }
            }
            load()
        }
        return result
    }

    // One automatic recovery attempt per screen entry; never loop on failed uploads.
    LaunchedEffect(owner, busy, loaded, showCreatorStorage) {
        if (!showCreatorStorage && !busy && loaded && !recoveryAttempted) {
            recoveryAttempted = true
            val entry = recoveryEntries.firstOrNull { it.attested && !it.paused &&
                creatorChoices.any { choice -> choice.optString("connectionId") == it.connectionId } }
            if (entry != null) runOperation { runCreator(entry) }
        }
    }

    fun pauseUpload() {
        val id = activeRecovery
        val current = job
        current?.cancel()
        if (id != null) scope.launch {
            current?.join()
            MobsterCreatorUploadRecovery.setPaused(context, owner, id, true)
            recoveryEntries = MobsterCreatorUploadRecovery.pending(context, owner)
            message = "Upload paused."
        }
    }

    val remoteRevision=MobsterRealtimeRevision(owner,"uploads","content")
    MobsterRealtimeRefresh(owner,remoteRevision,busy || showCreatorStorage) { runOperation { load() } }

    // Refresh only while this screen is open. The server remains authoritative.
    LaunchedEffect(owner) {
        while (true) {
            delay(15000)
            if (showCreatorStorage || busy || MobsterSession.accountId.value != owner || autoPublishIds.isEmpty()) continue
            runOperation {
                load()
                val finished = rows.filter { it.optString("publicationState") == "published" }.mapNotNull(::assetId).toSet()
                if (finished.any { it in autoPublishIds }) setAutoPublish(autoPublishIds - finished)
                for (asset in rows.filter(::canPublish)) {
                    val id = assetId(asset) ?: continue
                    if (id !in autoPublishIds) continue
                    MobsterSession.authenticated("POST", "/catalogue/assets/$id/publish",
                        expectedId = owner, idempotencyKey = keys.getOrPut("publish:$id") { UUID.randomUUID().toString() })
                    setAutoPublish(autoPublishIds - id)
                    message = "Media published."
                }
                load()
            }
        }
    }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        if (uris.isNotEmpty()) runOperation {
            val accepted = mutableListOf<UploadDraft>()
            val rejected = mutableListOf<String>()
            for (uri in uris.distinct()) {
                if (drafts.any { it.file.uri == uri }) continue
                try {
                    val file = MobsterNativeUpload.inspect(context, uri, Long.MAX_VALUE)
                    require(MobsterUploadFormats.accepts(file.mime, createMode?.mimeTypes.orEmpty())) {
                        "Choose the selected media type."
                    }
                    accepted += UploadDraft(file)
                } catch (cancelled: CancellationException) { throw cancelled }
                catch (failure: Exception) {
                    rejected += (failure.message ?: "Could not read a selected file.").take(300)
                }
            }
            if (accepted.isNotEmpty()) {
                drafts = drafts + accepted
                activeKey = accepted.first().file.key
                newUploadAttested = false
            }
            if (rejected.isNotEmpty()) message = "${rejected.size} not selected: " + rejected.take(3).joinToString("; ")
        }
    }
    BackHandler(enabled = uploading) { pauseUpload() }

    fun chooseMedia() {
        val filters = createMode?.mimeTypes?.toTypedArray() ?: arrayOf("image/*", "video/*", "audio/*")
        // Generic MIME providers and renamed media can still be inspected by extension.
        picker.launch(filters + arrayOf("application/octet-stream", "application/ogg", "application/x-matroska"))
    }

    fun uploadSelected() {
        if (busy || posterLoading || !newUploadAttested || drafts.isEmpty() ||
            drafts.any { !validTitle(it.title) || it.file.bytes > maxUploadBytes } ||
            MobsterSession.accountId.value != owner) return
        val batch = drafts.toList()
        runOperation {
            uploading = true
            progress = 0f
            storageChosen = true
            val connection = selectedConnection
            var published = 0
            for ((index, draft) in batch.withIndex()) {
                check(MobsterSession.accountId.value == owner)
                val file = draft.file
                if (file.bytes > maxUploadBytes) {
                    message = "$published published. Remaining files exceed available storage; choose another destination."
                    return@runOperation
                }
                activeKey = file.key
                message = "Uploading file ${index + 1} of ${batch.size}"
                val result = if (connection != null) {
                    val entry = MobsterCreatorUploadRecovery.prepare(context, owner, connection,
                        file.uri, file.bytes, file.mime, draft.title.trim(), true, customPoster = draft.poster,
                        terabox = creatorChoices.any { it.optString("connectionId") == connection &&
                            it.optString("provider") == "terabox" })
                    recoveryEntries = MobsterCreatorUploadRecovery.pending(context, owner)
                    runCreator(entry, refresh = false) { progress = (index + it) / batch.size }
                } else {
                    MobsterNativeUpload.upload(context, owner, file, draft.title.trim(), draft.poster) {
                        progress = (index + it) / batch.size
                    }
                }
                if (result.optString("publicationState") != "published") {
                    if (result.optString("state") == "rejected") {
                        drafts = drafts.filterNot { it.file.key == file.key }
                        newUploadAttested = false
                        message = "$published published. ${file.name} rejected by storage or format verification. Other files retained."
                    } else {
                        message = "$published published. File ${index + 1} not confirmed; remaining files kept for retry."
                    }
                    load()
                    return@runOperation
                }
                published++
                drafts = drafts.filterNot { it.file.key == file.key }
                MobsterHomePublication.published()
                progress = (index + 1f) / batch.size
                if (index < batch.lastIndex) load()
            }
            newUploadAttested = false
            activeKey = null
            load()
            message = "$published published."
        }
    }

    // Keep selected URI, destination and attestation in the same composition
    // while opening storage. Refresh the authoritative policy when returning.
    if (showCreatorStorage) {
        val returnToUpload = {
            showCreatorStorage = false
            runOperation { load() }
        }
        BackHandler { returnToUpload() }
        MobsterCreatorStorageRoute(owner, onBack = returnToUpload)
        return
    }

    val destination = creatorChoices.firstOrNull { it.optString("connectionId") == selectedConnection }
    var storageMenu by remember(owner) { mutableStateOf(false) }
    val activeOwner by MobsterSession.accountId.collectAsState()
    val file = selected.takeIf { activeOwner == owner }
    val canChoose = !busy && !posterLoading && activeOwner == owner
    val canUpload = !busy && !posterLoading && activeOwner == owner && file != null && newUploadAttested && drafts.all { validTitle(it.title) && it.file.bytes <= maxUploadBytes }

    Column(Modifier.fillMaxSize()) {
        CreationHeader(if (createMode != null) {
            if (file == null) createMode.label else "Add details"
        } else "My uploads", onBack, close = createMode != null && file == null, enabled = !busy,
            action = {
                IconButton(enabled = !busy, onClick = { runOperation { load() } }) {
                    Icon(Icons.Outlined.Refresh, "Refresh")
                }
            })
        LazyColumn(Modifier.weight(1f).fillMaxWidth(),
            contentPadding = PaddingValues(bottom = 12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (drafts.isNotEmpty() && activeOwner == owner) {
                item {
                    Text("${drafts.size} selected", modifier = Modifier.padding(horizontal = MobsterSpacing.md),
                        style = MaterialTheme.typography.titleMedium)
                }
                items(drafts, key = { it.file.key }) { draft ->
                    Row(Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md),
                        verticalAlignment = Alignment.CenterVertically) {
                        TextButton(enabled = !busy && !posterLoading, onClick = { activeKey = draft.file.key },
                            modifier = Modifier.weight(1f)) {
                            Text((if (file?.key == draft.file.key) "✓ " else "") + draft.title,
                                maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                        IconButton(enabled = !busy && !posterLoading, onClick = {
                            drafts = drafts.filterNot { it.file.key == draft.file.key }
                            newUploadAttested = false
                        }) { Icon(Icons.Outlined.Close, "Remove selected file") }
                    }
                }
            }
            item {
                if (file != null) SelectedCreationMedia(file, customPoster)
                Column(Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md),
                    verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (file != null) {
                        CreationCreatorIdentity(owner)
                        HorizontalDivider(color = MaterialTheme.colorScheme.outline.copy(alpha = .35f))
                        OutlinedTextField(
                            value = uploadTitle,
                            onValueChange = { if (it.length <= 255 && it.none { c -> c.code < 32 }) updateDraft(file.key) { draft -> draft.copy(title = it) } },
                            label = { Text("Title") }, singleLine = true, enabled = !busy,
                            isError = !validTitle(uploadTitle), modifier = Modifier.fillMaxWidth()
                        )
                        if (file.mime.startsWith("video/")) {
                            MobsterListRow(Icons.Outlined.Image, if (customPoster == null) "Choose thumbnail" else "Change thumbnail",
                                horizontalPadding = 0.dp, subtitle = "Photo cropped to 16:9",
                                onClick = if (!busy && !posterLoading) ({ posterPicker.launch(arrayOf("image/jpeg", "image/png", "image/webp")) }) else null)
                            if (posterLoading) LinearProgressIndicator(Modifier.fillMaxWidth())
                            if (customPoster != null) TextButton(enabled = !busy && !posterLoading, onClick = { updateDraft(file.key) { it.copy(poster = null) }; newUploadAttested = false }) {
                                Text("Use automatic thumbnail")
                            }
                        }
                        Text("Selected file", color = MaterialTheme.colorScheme.onSurfaceVariant,
                            style = MaterialTheme.typography.labelMedium)
                        Text(file.name, style = MaterialTheme.typography.bodyLarge,
                            maxLines = 3, overflow = TextOverflow.Ellipsis)
                        Text(Formatter.formatFileSize(context, file.bytes),
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                        HorizontalDivider(color = MaterialTheme.colorScheme.outline.copy(alpha = .35f))
                        MobsterListRow(Icons.Outlined.InsertDriveFile, "Add more files",
                            horizontalPadding = 0.dp, onClick = if (canChoose) ({ chooseMedia() }) else null)
                    } else {
                        if (createMode != null) CreationCreatorIdentity(owner)
                        if (createMode == null) {
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                FilledTonalButton(enabled = !busy,
                                    onClick = { showCreatorStorage = true }) { Text("Connect storage") }
                                OutlinedButton(enabled = canChoose, onClick = { chooseMedia() }) { Text("Choose files") }
                            }
                        } else {
                            OutlinedButton(enabled = canChoose, onClick = { chooseMedia() },
                                modifier = Modifier.fillMaxWidth().heightIn(min = 56.dp)) {
                                Icon(Icons.Outlined.CloudUpload, null)
                                Spacer(Modifier.width(8.dp))
                                Text("Choose files")
                            }
                        }
                    }
                    Box {
                        MobsterListRow(Icons.Outlined.Cloud, "Storage",
                            horizontalPadding = 0.dp, subtitle = if (selectedConnection != null) storageLabel(destination)
                                else if (platformLimit > 0L) "Mobster" else "Unavailable",
                            onClick = if (!busy) ({ storageMenu = true }) else null)
                        DropdownMenu(expanded = storageMenu, onDismissRequest = { storageMenu = false }) {
                            creatorChoices.forEachIndexed { index, choice ->
                                DropdownMenuItem(text = { Text(storageLabel(choice) + if (creatorChoices.size > 1) " " + (index + 1) else "") },
                                    onClick = {
                                        storageChosen = true
                                        selectedConnection = choice.getString("connectionId")
                                        maxUploadBytes = choice.optLong("maxUploadBytes").coerceAtLeast(0L)
                                        storageMenu = false
                                    })
                            }
                            if (platformLimit > 0L) DropdownMenuItem(text = { Text("Mobster storage") },
                                onClick = {
                                    storageChosen = true
                                    selectedConnection = null
                                    maxUploadBytes = platformLimit
                                    storageMenu = false
                                })
                            DropdownMenuItem(text = { Text("Connect storage") }, onClick = {
                                storageMenu = false
                                showCreatorStorage = true
                            })
                        }
                    }
                    if (destination?.optString("provider") == "terabox") {
                        Text("Mobster transfers your media to TeraBox and streams it to viewers.",
                            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Text(if (maxUploadBytes == 1024L * 1024L * 1024L) "Up to 1 GiB per file"
                        else if (maxUploadBytes > 0L) "Up to " + Formatter.formatFileSize(context, maxUploadBytes) + " per file"
                        else "Uploads temporarily unavailable",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    if (file != null) {
                        if (maxUploadBytes > 0 && drafts.any { it.file.bytes > maxUploadBytes }) Text(
                            "One or more files exceed this storage limit. Choose another destination or remove those files.",
                            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                        Row(Modifier.fillMaxWidth().heightIn(min = 48.dp)
                            .toggleable(value = newUploadAttested, enabled = !busy, role = Role.Checkbox,
                                onValueChange = { newUploadAttested = it }),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            Checkbox(checked = newUploadAttested, enabled = !busy, onCheckedChange = null)
                            Text("I own all selected media and thumbnails or have permission to publish them publicly.",
                                style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                    if (uploading) {
                        LinearProgressIndicator(progress = { progress }, modifier = Modifier.fillMaxWidth())
                        Text(if (progress >= 1f) "Publishing…" else "Uploading " + (progress * 100).toInt().coerceAtMost(99) + "%")
                        TextButton(onClick = { pauseUpload() }) { Text(if (activeRecovery != null) "Pause upload" else "Cancel upload") }
                    } else if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                    if (message.isNotBlank()) Text(message, style = MaterialTheme.typography.bodySmall)
                    if (createMode == null && loaded && rows.isEmpty() && recoveryEntries.isEmpty() && !busy)
                        Text("No uploads yet.", style = MaterialTheme.typography.bodyMedium)
                }
            }
            items(recoveryEntries, key = { "recovery:" + it.uploadId }) { entry ->
                Column(Modifier.fillMaxWidth().padding(8.dp)) {
                    Text("Pending cloud upload")
                    Text(if (entry.paused) "Paused" else "Awaiting completion", style = MaterialTheme.typography.bodySmall)
                    Row {
                        TextButton(enabled = !busy && entry.attested &&
                            creatorChoices.any { it.optString("connectionId") == entry.connectionId },
                            onClick = { runOperation { runCreator(entry) } }) { Text("Resume") }
                        TextButton(enabled = !busy, onClick = { runOperation {
                            MobsterCreatorUploadRecovery.cancel(context, owner, entry.uploadId)
                            recoveryEntries = MobsterCreatorUploadRecovery.pending(context, owner)
                            load()
                        } }) { Text("Cancel") }
                    }
                }
            }
            if (createMode == null) items(rows, key = { it.getString("uploadId") }) { asset ->
                val id = assetId(asset)
                if (id != null && asset.optString("publicationState") == "published" &&
                    asset.optString("visibility") == "public" && asset.optString("availabilityState") == "available" &&
                    eligibleAsset(asset)) {
                    val post = remember(asset) {
                        NativePost(JSONObject(asset.toString()).put("assetId", id).put("creatorId", owner)
                            .put("title", asset.optString("fileName")))
                    }
                    var expanded by remember(owner, id) { mutableStateOf(false) }
                    Column(Modifier.padding(horizontal = MobsterSpacing.md)) {
                        CompactUploadRow(owner, asset, "Published · " + post.kind.replaceFirstChar { it.uppercase() },
                            onClick = { expanded = !expanded })
                        if (expanded) {
                            NativePostCard(owner, post, onWithdraw = { if (!busy) withdrawAsset = id }) {}
                            if (!asset.optBoolean("creatorCloud") && post.kind == "audio")
                                TextButton(enabled = !busy, onClick = { offlineAsset = id }) { Text("Listener downloads") }
                        }
                    }
                    return@items
                }
                val ready = id != null && canPublish(asset)
                Column(Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md),
                    verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        val status = when {
                            asset.optBoolean("creatorCloud") && asset.optString("availabilityState") == "unavailable" -> "Cloud file unavailable"
                            asset.optString("publicationState") == "published" -> "Public"
                            asset.optString("uploadState") == "rejected" -> "Rejected"
                            asset.optString("publicationState") == "removed" -> "Not published"
                            asset.optString("safetyState") == "quarantined" -> "Blocked by security check"
                            asset.optString("uploadState") != "verified" -> "Upload incomplete"
                            !eligibleAsset(asset) -> "Private · unsupported media type"
                            ready -> "Ready to publish"
                            asset.optString("rightsReviewState") == "not_submitted" -> "Rights confirmation required"
                            asset.optString("safetyState") !in setOf("clean","unscanned") -> "Waiting for safety verification"
                            else -> "Waiting for publication approval"
                        }
                        CompactUploadRow(owner, asset, status)
                        if (id != null && eligibleAsset(asset)) {
                            if (id in autoPublishIds && asset.optString("publicationState") != "published") {
                                Text("Auto-publish enabled", style = MaterialTheme.typography.labelSmall)
                                TextButton(onClick = { setAutoPublish(autoPublishIds - id) }) { Text("Cancel auto-publish") }
                            }
                            if (asset.optString("rightsReviewState") == "not_submitted" &&
                                asset.optString("uploadState") == "verified") {
                                TextButton(enabled = !busy, onClick = {
                                    rights = "owns"; detail = ""; attested = false; declaration = id
                                }) { Text("Submit rights declaration") }
                            }
                            if (ready) Button(enabled = !busy, onClick = { publish = id }) { Text("Publish asset") }
                            if (asset.optString("publicationState") == "published") {
                                TextButton(enabled = !busy, onClick = { withdrawAsset = id }) { Text("Withdraw") }
                            }
                            if (!asset.optBoolean("creatorCloud") && asset.optString("mediaType") == "audio" &&
                                asset.optString("publicationState") == "published" &&
                                asset.optString("visibility") == "public") {
                                TextButton(enabled = !busy, onClick = { offlineAsset = id }) { Text("Listener downloads") }
                            }
                        }
                    }
            }
        }
        if (file != null) {
            Surface(color = MaterialTheme.colorScheme.background, tonalElevation = 0.dp) {
                Button(enabled = canUpload, onClick = { uploadSelected() },
                    shape = RoundedCornerShape(24.dp),
                    modifier = Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md, vertical = 8.dp)
                        .heightIn(min = 48.dp)) { Text(if (drafts.size == 1) "Upload & publish" else "Upload ${drafts.size} files") }
            }
        }
    }
    withdrawAsset?.let { id ->
        AlertDialog(onDismissRequest = { withdrawAsset = null }, title = { Text("Withdraw media?") },
            text = { Text("Remove this media from public listings. The stored file is retained.") },
            confirmButton = { TextButton(onClick = {
                withdrawAsset = null
                runOperation {
                    MobsterSession.authenticated("POST", "/me/posts/withdraw",
                        JSONObject().put("assetId", id), expectedId = owner)
                    MobsterHomePublication.published()
                    load()
                }
            }) { Text("Withdraw") } },
            dismissButton = { TextButton(onClick = { withdrawAsset = null }) { Text("Cancel") } })
    }
    offlineAsset?.let { id ->
        MobsterMusicOfflinePolicyDialog(owner, id, onDismiss = { offlineAsset = null })
    }
    declaration?.let { id ->
        AlertDialog(onDismissRequest = { declaration = null }, title = { Text("Media rights") },
            text = {
                Column {
                    listOf("owns" to "I own this media", "permission" to "I have permission",
                        "licensed" to "I have a license", "public_domain" to "Public domain").forEach { (value, label) ->
                        Row {
                            RadioButton(selected = rights == value, onClick = { rights = value })
                            TextButton(onClick = { rights = value }) { Text(label) }
                        }
                    }
                    OutlinedTextField(detail, { detail = it.take(2000) }, label = { Text("Rights details") })
                    Row {
                        Checkbox(checked = attested, onCheckedChange = { attested = it })
                        Text("I confirm that I have the rights to publish this media.")
                    }
                }
            }, confirmButton = {
                TextButton(enabled = attested && !busy, onClick = {
                    val body = JSONObject().put("rightsBasis", rights).put("rightsDetail", detail)
                        .put("statementVersion","2026-12-03").put("attested", true)
                    val key = keys.getOrPut("rights:" + id + ":" + body.toString()) { UUID.randomUUID().toString() }
                    declaration = null
                    runOperation {
                        MobsterSession.authenticated("POST", "/catalogue/assets/$id/rights-declarations",
                            body, expectedId = owner, idempotencyKey = key)
                        setAutoPublish(autoPublishIds + id)
                        message = "Rights confirmed. Automatic publication queued."
                        load()
                    }
                }) { Text("Submit") }
            }, dismissButton = { TextButton(onClick = { declaration = null }) { Text("Cancel") } })
    }
    publish?.let { id ->
        AlertDialog(onDismissRequest = { publish = null }, title = { Text("Publish media?") },
            text = { Text("This approved asset will become publicly available and can be attached to a community post.") },
            confirmButton = { TextButton(onClick = {
                publish = null
                runOperation {
                    MobsterSession.authenticated("POST", "/catalogue/assets/$id/publish",
                        expectedId = owner, idempotencyKey = keys.getOrPut("publish:$id") { UUID.randomUUID().toString() })
                    message = "Asset published."
                    load()
                }
            }) { Text("Publish") } },
            dismissButton = { TextButton(onClick = { publish = null }) { Text("Cancel") } })
    }
}

@Composable
private fun SelectedCreationMedia(file: MobsterNativeUpload.Selection, customPoster: ByteArray? = null) {
    val context = LocalContext.current
    val isVideo = file.mime.startsWith("video/")
    val isImage = file.mime.startsWith("image/")
    val frame by produceState<Bitmap?>(null, file.key) {
        if (isVideo) value = withContext(Dispatchers.IO) {
            val reader = MediaMetadataRetriever()
            try {
                reader.setDataSource(context, file.uri)
                reader.getScaledFrameAtTime(0L, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, 640, 640)
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { null }
            finally { runCatching { reader.release() } }
        }
    }
    val previewFrame = remember(customPoster) {
        customPoster?.let { android.graphics.BitmapFactory.decodeByteArray(it, 0, it.size) }
    } ?: frame
    Box(Modifier.fillMaxWidth().aspectRatio(if (isImage || isVideo) 16f / 9f else 2f)
        .clip(RoundedCornerShape(0.dp))
        .background(MaterialTheme.colorScheme.surfaceVariant),
        contentAlignment = Alignment.Center) {
        when {
            isImage -> AsyncImage(model = ImageRequest.Builder(context).data(file.uri).size(720)
                .diskCachePolicy(CachePolicy.DISABLED).memoryCachePolicy(CachePolicy.DISABLED).build(),
                contentDescription = "Selected photo", contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize())
            previewFrame != null -> Image(previewFrame.asImageBitmap(), if (customPoster != null) "Custom thumbnail preview" else "Selected video preview",
                contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
            isVideo -> Icon(Icons.Outlined.PlayCircleOutline, "Video preview unavailable",
                modifier = Modifier.size(48.dp))
            else -> Row(Modifier.fillMaxWidth().padding(20.dp), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                Icon(Icons.Outlined.MusicNote, null, modifier = Modifier.size(56.dp))
                Column(Modifier.weight(1f)) {
                    Text(file.name, style = MaterialTheme.typography.titleMedium,
                        maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text("Audio · " + Formatter.formatFileSize(context, file.bytes),
                        color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}

@Composable
private fun CompactUploadRow(owner: String, asset: JSONObject, status: String, onClick: (() -> Unit)? = null) {
    val context = LocalContext.current
    val kind = asset.optString("mediaType")
    val id = asset.optString("contentId").takeIf { it.isNotBlank() && it != "null" }
    val public = id != null && asset.optString("publicationState") == "published" &&
        asset.optString("availabilityState") == "available" && asset.optString("visibility") == "public" &&
        asset.optString("uploadState") == "verified"
    val activeOwner by MobsterSession.accountId.collectAsState()
    var imageUrl by remember(owner, id) { mutableStateOf<String?>(null) }
    LaunchedEffect(owner, id, public, activeOwner) {
        imageUrl = null
        if (public && kind == "image" && activeOwner == owner && id != null) try {
            val grant = MobsterCommunityMedia.grant(owner, id, asset = true)
            if (grant.optString("mediaType") == "image" && MobsterSession.accountId.value == owner)
                imageUrl = grant.getString("url")
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { /* Respect unavailable media; keep icon fallback. */ }
    }
    val video = if (public && kind == "video" && activeOwner == owner && id != null)
        nativePoster(MobsterCommunityMedia.reference(id, true)) else null
    Row(Modifier.fillMaxWidth().heightIn(min = 64.dp)
        .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Box(Modifier.width(108.dp).height(60.dp).clip(RoundedCornerShape(8.dp))
            .background(MaterialTheme.colorScheme.surfaceVariant), contentAlignment = Alignment.Center) {
            Icon(when (kind) {
                "image" -> Icons.Outlined.Image
                "video" -> Icons.Outlined.PlayCircleOutline
                "audio" -> Icons.Outlined.MusicNote
                else -> Icons.Outlined.InsertDriveFile
            }, null, modifier = Modifier.size(24.dp))
            if (activeOwner == owner && public) {
                video?.let { Image(it.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
                imageUrl?.let { AsyncImage(model = ImageRequest.Builder(context).data(it).size(216)
                    .diskCachePolicy(CachePolicy.DISABLED).memoryCachePolicy(CachePolicy.DISABLED).build(),
                    contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize()) }
            }
        }
        Column(Modifier.weight(1f)) {
            Text(asset.optString("fileName").takeIf { it.isNotBlank() && it != "null" }
                ?: asset.optString("mediaType").replaceFirstChar { it.uppercase() }.ifBlank { "Upload" },
                maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleSmall)
            Text(status, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (onClick != null) Icon(Icons.Outlined.ExpandMore, "Show upload actions")
    }
}
