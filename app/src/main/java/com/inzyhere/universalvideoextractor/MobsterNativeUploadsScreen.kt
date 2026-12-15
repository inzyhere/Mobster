package com.inzyhere.universalvideoextractor

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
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

@Composable
internal fun MobsterNativeUploadsScreen(owner: String, onBack: () -> Unit,
                                      createMode: MobsterCreateMode? = null) {
    var showCreatorStorage by remember(owner) { mutableStateOf(false) }
    if (showCreatorStorage) {
        BackHandler { showCreatorStorage = false }
        MobsterCreatorStorageRoute(owner, onBack = { showCreatorStorage = false })
        return
    }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var rows by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var selected by remember(owner) { mutableStateOf<MobsterNativeUpload.Selection?>(null) }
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
    var newUploadAttested by remember(owner, selected?.key) { mutableStateOf(false) }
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
            finally { busy = false; uploading = false; activeRecovery = null }
        }
    }

    LaunchedEffect(owner) {
        try { load() }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { message = "Could not load uploads." }
        finally { busy = false }
    }

    suspend fun runCreator(entry: MobsterCreatorUploadRecovery.Entry) {
        activeRecovery = entry.uploadId
        uploading = true
        progress = 0f
        try {
            val result = MobsterCreatorUploadRecovery.resumeAndPublish(context, owner, entry.uploadId) { progress = it }
            if (result.optString("publicationState") == "published") MobsterHomePublication.published()
            message = when {
                result.optString("publicationState") == "published" -> "Published."
                result.optString("state") == "rejected" -> "Upload rejected."
                else -> "Publication was not confirmed."
            }
            selected = null
        } finally {
            recoveryEntries = MobsterCreatorUploadRecovery.pending(context, owner)
        }
        load()
    }

    // One automatic recovery attempt per screen entry; never loop on failed uploads.
    LaunchedEffect(owner, busy, loaded) {
        if (!busy && loaded && !recoveryAttempted) {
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
    MobsterRealtimeRefresh(owner,remoteRevision,busy) { runOperation { load() } }

    // Refresh only while this screen is open. The server remains authoritative.
    LaunchedEffect(owner) {
        while (true) {
            delay(15000)
            if (busy || MobsterSession.accountId.value != owner || autoPublishIds.isEmpty()) continue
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

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) runOperation {
            val file = MobsterNativeUpload.inspect(context, uri, maxUploadBytes)
            require(createMode == null || file.mime in createMode.mimeTypes) { "Choose the selected media type." }
            selected = file
        }
    }
    BackHandler(enabled = uploading) { pauseUpload() }

    Column(Modifier.fillMaxSize().padding(MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            TextButton(onClick = onBack, enabled = !busy) { Text("Back") }
            TextButton(onClick = { runOperation { load() } }, enabled = !busy) { Text("Refresh") }
        }
        Text(createMode?.label ?: "My uploads", style = MaterialTheme.typography.headlineSmall)
        TextButton(enabled = !busy, onClick = { showCreatorStorage = true }) { Text("Connect storage") }
        if (creatorChoices.isNotEmpty() || selectedConnection != null) {
            val destination = creatorChoices.firstOrNull { it.optString("connectionId") == selectedConnection }
            var storageMenu by remember { mutableStateOf(false) }
            Box {
                TextButton(enabled = !busy, onClick = { storageMenu = true }) {
                    Text(if (selectedConnection != null) "Storage: " + storageLabel(destination) else "Storage: Mobster")
                }
                DropdownMenu(expanded = storageMenu, onDismissRequest = { storageMenu = false }) {
                    creatorChoices.forEachIndexed { index, choice ->
                        DropdownMenuItem(text = { Text(storageLabel(choice) + if (creatorChoices.size > 1) " " + (index + 1) else "") },
                            onClick = {
                                storageChosen = true
                                selectedConnection = choice.getString("connectionId")
                                maxUploadBytes = choice.optLong("maxUploadBytes").coerceAtLeast(0L)
                                selected = null
                                storageMenu = false
                            })
                    }
                    if (platformLimit > 0L) DropdownMenuItem(text = { Text("Mobster storage") },
                        onClick = {
                            storageChosen = true
                            selectedConnection = null; maxUploadBytes = platformLimit
                            selected = null; storageMenu = false
                        })
                }
            }
            if (destination?.optString("provider") == "terabox") {
                Text("Mobster transfers your media to TeraBox and streams it to viewers.",
                    style = MaterialTheme.typography.bodySmall)
            }
        } else if (platformLimit > 0L) {
            Text("Storage: Mobster", style = MaterialTheme.typography.bodySmall)
        }
        Text(if (maxUploadBytes > 0L) {
            val limit = if (maxUploadBytes >= 1048576L) "${maxUploadBytes / 1048576L} MiB" else "$maxUploadBytes bytes"
            "Photos, videos and MP3 · up to $limit"
        } else "Uploads temporarily unavailable",
            style = MaterialTheme.typography.bodySmall)
        OutlinedButton(enabled = !busy && maxUploadBytes > 0L, onClick = {
            picker.launch(createMode?.mimeTypes?.toTypedArray() ?: arrayOf("image/jpeg","image/png","image/gif","image/webp","video/mp4","video/webm","audio/mpeg","audio/mp3"))
        }) {
            Icon(Icons.Outlined.CloudUpload, null)
            Spacer(Modifier.width(8.dp))
            Text("Choose file")
        }
        selected?.let { file ->
            Text(file.name + " · " + ((file.bytes + 1048575) / 1048576) + " MiB")
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Checkbox(checked = newUploadAttested, onCheckedChange = { newUploadAttested = it })
                Text("I own this media or have permission to publish it publicly.", Modifier.padding(top = 12.dp),
                    style = MaterialTheme.typography.bodySmall)
            }
            Button(enabled = !busy && newUploadAttested && file.bytes <= maxUploadBytes, onClick = {
                runOperation {
                    uploading = true
                    progress = 0f
                    storageChosen = true
                    val connection = selectedConnection
                    if (connection != null) {
                        val entry = MobsterCreatorUploadRecovery.prepare(context, owner, connection,
                            file.uri, file.bytes, file.mime, file.name, newUploadAttested,
                            terabox = creatorChoices.any { it.optString("connectionId") == connection &&
                                it.optString("provider") == "terabox" })
                        recoveryEntries = MobsterCreatorUploadRecovery.pending(context, owner)
                        runCreator(entry)
                        return@runOperation
                    }
                    val result = MobsterNativeUpload.upload(context, owner, file) { progress = it }
                    selected = null
                    load()
                    message = when {
                        result.optString("publicationState") == "published" -> {
                            MobsterHomePublication.published()
                            "Published."
                        }
                        result.optString("state") == "rejected" -> "Upload rejected."
                        else -> "Publication was not confirmed. Refresh to check."
                    }
                }
            }) { Text("Upload & publish") }
        }
        if (uploading) {
            LinearProgressIndicator(progress = { progress }, modifier = Modifier.fillMaxWidth())
            Text(if (progress >= 1f) "Publishing…" else "Uploading " + (progress * 100).toInt().coerceAtMost(99) + "%")
            TextButton(onClick = { pauseUpload() }) { Text(if (activeRecovery != null) "Pause upload" else "Cancel upload") }
        } else if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (message.isNotBlank()) Text(message, style = MaterialTheme.typography.bodySmall)
        if (loaded && rows.isEmpty() && recoveryEntries.isEmpty() && !busy) Text("No uploads yet.")
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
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
            items(rows, key = { it.getString("uploadId") }) { asset ->
                val id = assetId(asset)
                if (id != null && asset.optString("publicationState") == "published" &&
                    asset.optString("visibility") == "public" && asset.optString("availabilityState") == "available" &&
                    eligibleAsset(asset)) {
                    val post = remember(asset) {
                        NativePost(JSONObject(asset.toString()).put("assetId", id).put("creatorId", owner)
                            .put("title", asset.optString("fileName")))
                    }
                    NativePostCard(owner, post, onWithdraw = { if (!busy) withdrawAsset = id }) {}
                    if (!asset.optBoolean("creatorCloud") && post.kind == "audio")
                        TextButton(enabled = !busy, onClick = { offlineAsset = id }) { Text("Listener downloads") }
                    return@items
                }
                val ready = id != null && canPublish(asset)
                MobsterGlassSurface(modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        MobsterListRow(
                            icon = when (asset.optString("mediaType")) {
                                "image" -> Icons.Outlined.Image
                                "video" -> Icons.Outlined.PlayCircleOutline
                                "audio" -> Icons.Outlined.MusicNote
                                else -> Icons.Outlined.InsertDriveFile
                            },
                            title = asset.optString("mediaType").replaceFirstChar { it.uppercase() }.ifBlank { "Upload" }
                        )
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
                        Text(status, style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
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
