package com.inzyhere.universalvideoextractor

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.UUID

@Composable
internal fun MobsterNativeUploadsScreen(owner: String, onBack: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var rows by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var selected by remember(owner) { mutableStateOf<MobsterNativeUpload.Selection?>(null) }
    var busy by remember(owner) { mutableStateOf(true) }
    var uploading by remember(owner) { mutableStateOf(false) }
    var progress by remember(owner) { mutableFloatStateOf(0f) }
    var message by remember(owner) { mutableStateOf("") }
    var loaded by remember(owner) { mutableStateOf(false) }
    var job by remember(owner) { mutableStateOf<Job?>(null) }
    var declaration by remember(owner) { mutableStateOf<String?>(null) }
    var publish by remember(owner) { mutableStateOf<String?>(null) }
    var offlineAsset by remember(owner) { mutableStateOf<String?>(null) }
    var rights by remember(owner) { mutableStateOf("owns") }
    var attested by remember(owner) { mutableStateOf(false) }
    var detail by remember(owner) { mutableStateOf("") }
    val keys = remember(owner) { mutableMapOf<String,String>() }

    suspend fun load() {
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
                message = if (failure.status == 503) "Upload service unavailable. No upload confirmed."
                    else "Could not confirm the operation. Refresh or retry."
            } catch (_: Exception) { message = "Could not confirm the operation. Refresh or retry." }
            finally { busy = false; uploading = false }
        }
    }

    LaunchedEffect(owner) {
        try { load() }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { message = "Could not load uploads." }
        finally { busy = false }
    }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) runOperation {
            selected = MobsterNativeUpload.inspect(context, uri)
        }
    }
    BackHandler(enabled = uploading) { job?.cancel() }

    Column(Modifier.fillMaxSize().padding(MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            TextButton(onClick = onBack, enabled = !busy) { Text("Back") }
            TextButton(onClick = { runOperation { load() } }, enabled = !busy) { Text("Refresh") }
        }
        Text("My uploads", style = MaterialTheme.typography.headlineSmall)
        Text("Up to 100 MiB. Publishing requires safety, rights and moderation approval.",
            style = MaterialTheme.typography.bodySmall)
        OutlinedButton(enabled = !busy, onClick = {
            picker.launch(arrayOf("image/jpeg","image/png","image/gif","image/webp","video/mp4","video/webm","audio/mpeg","audio/mp3"))
        }) { Text("Choose file") }
        selected?.let { file ->
            Text(file.name + " · " + ((file.bytes + 1048575) / 1048576) + " MiB")
            Button(enabled = !busy, onClick = {
                runOperation {
                    uploading = true
                    progress = 0f
                    MobsterNativeUpload.upload(context, owner, file) { progress = it }
                    selected = null
                    message = "Upload verified. Submit rights and await approval."
                    load()
                }
            }) { Text("Upload for public review") }
        }
        if (uploading) {
            LinearProgressIndicator(progress = { progress }, modifier = Modifier.fillMaxWidth())
            Text(if (progress >= 1f) "Verifying uploaded file…" else "Uploading " + (progress * 100).toInt() + "%")
            TextButton(onClick = { job?.cancel() }) { Text("Cancel upload") }
        } else if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (message.isNotBlank()) Text(message, style = MaterialTheme.typography.bodySmall)
        if (loaded && rows.isEmpty() && !busy) Text("No uploads yet.")
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(rows, key = { it.getString("uploadId") }) { asset ->
                val id = asset.optString("contentId").takeIf { !asset.isNull("contentId") && it.isNotBlank() }
                val ready = id != null && asset.optString("publicationState") == "draft" &&
                    asset.optString("rightsState") == "cleared" && asset.optString("moderationState") == "approved" &&
                    asset.optString("safetyState") == "clean" && asset.optString("availabilityState") == "available"
                MobsterGlassSurface(modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(asset.optString("fileName"), style = MaterialTheme.typography.titleSmall)
                        Text("Upload: " + asset.optString("uploadState"))
                        if (id != null) {
                            Text("Rights: " + asset.optString("rightsState") + " · " + asset.optString("rightsReviewState"))
                            Text("Safety: " + asset.optString("safetyState") + " · Review: " + asset.optString("moderationState"))
                            Text("Publication: " + asset.optString("publicationState"))
                            if (asset.optString("rightsReviewState") == "not_submitted" &&
                                asset.optString("uploadState") == "verified") {
                                TextButton(enabled = !busy, onClick = {
                                    rights = "owns"; detail = ""; attested = false; declaration = id
                                }) { Text("Submit rights declaration") }
                            }
                            if (ready) Button(enabled = !busy, onClick = { publish = id }) { Text("Publish asset") }
                            if (asset.optString("mediaType") == "audio" &&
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
                        message = "Rights declaration submitted for review."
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
