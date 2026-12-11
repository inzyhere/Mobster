package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun MobsterReportDialog(owner: String, post: String, comment: String?, onDismiss: () -> Unit) {
    val scope = rememberCoroutineScope()
    var reason by remember(owner,post,comment) { mutableStateOf<String?>(null) }
    var busy by remember(owner,post,comment) { mutableStateOf(false) }
    var accepted by remember(owner,post,comment) { mutableStateOf(false) }
    var failed by remember(owner,post,comment) { mutableStateOf(false) }
    AlertDialog(onDismissRequest = { if (!busy) onDismiss() },
        title = { Text(if (accepted) "Report received" else "Report content") },
        text = {
            if (accepted) Text("Your report has been submitted for independent review.")
            else Column {
                listOf("spam" to "Spam", "harassment" to "Harassment",
                    "sexual_content" to "Sexual content", "violence" to "Violence",
                    "rights" to "Rights concern", "other" to "Other").forEach { (key,label) ->
                    Row {
                        RadioButton(selected = reason == key,onClick = { reason = key },enabled = !busy)
                        TextButton(onClick = { reason = key },enabled = !busy) { Text(label) }
                    }
                }
                if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (failed) Text("Could not confirm report. Retry.",color = MaterialTheme.colorScheme.error)
            }
        },
        confirmButton = {
            if (accepted) TextButton(onClick = onDismiss) { Text("Done") }
            else TextButton(enabled = !busy && reason != null,onClick = {
                val body = JSONObject().put("postId",post).put("reason",reason)
                comment?.let { body.put("commentId",it) }
                busy = true
                failed = false
                scope.launch {
                    try {
                        MobsterSession.authenticated("POST","/community/reports",body,expectedId = owner)
                        if (MobsterSession.accountId.value == owner) accepted = true
                    } catch (cancelled: CancellationException) { throw cancelled }
                    catch (_: Exception) { failed = true }
                    finally { busy = false }
                }
            }) { Text("Submit report") }
        },
        dismissButton = { if (!accepted) TextButton(enabled = !busy,onClick = onDismiss) { Text("Cancel") } })
}

private data class ReviewQueue(val path: String, val label: String, val idKey: String,
                               val rights: Boolean = false, val patch: Boolean = false,
                               val readOnly: Boolean = false)
private data class ReviewDecision(val queue: ReviewQueue, val id: String, val value: String)
private val contentQueues = listOf(
    ReviewQueue("reports", "Reports", "reportId"),
    ReviewQueue("comments", "Pending comments", "commentId"),
    ReviewQueue("social-posts", "Pending posts", "postId", patch = true),
    ReviewQueue("catalogue-assets", "Media review", "contentId", patch = true),
    ReviewQueue("safety", "Safety scan status", "contentId", readOnly = true)
)
private val rightsQueues = listOf(
    ReviewQueue("rights-declarations", "Post rights", "declarationId", rights = true, patch = true),
    ReviewQueue("asset-rights-declarations", "Media rights", "declarationId", rights = true, patch = true)
)

@Composable
internal fun MobsterNativeReportQueue(owner: String, onBack: () -> Unit) {
    val scope = rememberCoroutineScope()
    var available by remember(owner) { mutableStateOf<List<ReviewQueue>>(emptyList()) }
    var queue by remember(owner) { mutableStateOf<ReviewQueue?>(null) }
    var rows by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var busy by remember(owner) { mutableStateOf(true) }
    var error by remember(owner) { mutableStateOf("") }
    var decision by remember(owner) { mutableStateOf<ReviewDecision?>(null) }
    var note by remember(owner) { mutableStateOf("") }
    var reviewed by remember(owner) { mutableStateOf(false) }
    var menu by remember(owner) { mutableStateOf(false) }
    var revision by remember(owner) { mutableIntStateOf(0) }
    var preview by remember(owner) { mutableStateOf<String?>(null) }

    suspend fun load(selected: ReviewQueue) {
        val result = MobsterSession.authenticated("GET", "/moderation/" + selected.path + "?limit=25", expectedId = owner)
        if (MobsterSession.accountId.value != owner) return
        val array = result.getJSONArray("items")
        rows = List(array.length()) { array.getJSONObject(it) }.filter {
            it.optString("creatorId") != owner
        }
    }
    LaunchedEffect(owner, revision) {
        busy = true
        error = ""
        rows = emptyList()
        try {
            val access = MobsterSession.authenticated("GET", "/moderation/access", expectedId = owner)
            if (MobsterSession.accountId.value == owner) {
                available = (if (access.optBoolean("content")) contentQueues else emptyList()) +
                    (if (access.optBoolean("rights")) rightsQueues else emptyList())
                val selected = queue?.takeIf { it in available } ?: available.firstOrNull()
                queue = selected
                if (selected == null) error = "No moderation permissions."
                else load(selected)
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { error = "Moderation access or queue unavailable." }
        finally { busy = false }
    }

    fun choose(selected: ReviewQueue, id: String, value: String) {
        note = ""
        reviewed = false
        decision = ReviewDecision(selected, id, value)
    }

    Column(Modifier.fillMaxSize().padding(MobsterSpacing.md),verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(),horizontalArrangement = Arrangement.SpaceBetween) {
            TextButton(onClick = onBack) { Text("Back") }
            TextButton(enabled = !busy,onClick = { busy = true; revision++ }) { Text("Refresh") }
        }
        Text("Content moderation",style = MaterialTheme.typography.headlineSmall)
        Box {
            OutlinedButton(enabled = !busy && available.isNotEmpty(), onClick = { menu = true }) {
                Text(queue?.label ?: "Select queue")
            }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                available.forEach { selected ->
                    DropdownMenuItem(text = { Text(selected.label) }, onClick = {
                        menu = false
                        if (queue != selected) { queue = selected; busy = true; rows = emptyList(); revision++ }
                    })
                }
            }
        }
        if (queue?.readOnly == true) Text("Read-only scanner status. Safety clearance is controlled by the scanning worker, not this dashboard.")
        if (queue?.path == "catalogue-assets") Text("Preview is available only for verified, safety-clean media. Independently inspect the asset before approving.")
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error,color = MaterialTheme.colorScheme.error)
        if (!busy && error.isBlank() && rows.isEmpty()) Text("No reviewable items.")
        queue?.let { selected ->
            LazyColumn(Modifier.weight(1f),verticalArrangement = Arrangement.spacedBy(8.dp)) {
                items(rows,key = { it.getString(selected.idKey) }) { row ->
                    val id = row.getString(selected.idKey)
                    MobsterGlassSurface(modifier = Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(12.dp),verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text(row.optString("title").ifBlank { selected.label }, style = MaterialTheme.typography.titleSmall)
                            listOf("creatorUsername" to "Creator", "postType" to "Post type", "mediaType" to "Media",
                                "reason" to "Reason", "rightsBasis" to "Rights basis", "rightsDetail" to "Rights details",
                                "rightsState" to "Rights", "safetyState" to "Safety", "availabilityState" to "Availability",
                                "contentState" to "Content state", "postId" to "Post ID", "contentId" to "Asset ID",
                                "attachmentContentId" to "Attachment ID", "mimeType" to "MIME",
                                "scanJobState" to "Scan job", "scanAttempts" to "Attempts", "scanError" to "Last scan error").forEach { (field,label) ->
                                row.optString(field).takeIf { it.isNotBlank() && it != "null" }?.let { Text("$label: $it") }
                            }
                            row.optString("body").takeIf { it.isNotBlank() && it != "null" }?.let { Text(it) }
                            Text(id, style = MaterialTheme.typography.labelSmall)
                            val previewId = when (selected.path) {
                                "catalogue-assets" -> row.optString("contentId")
                                "social-posts" -> row.optString("attachmentContentId")
                                else -> ""
                            }.takeIf { it.isNotBlank() && it != "null" }
                            if (previewId != null) TextButton(enabled = !busy,
                                onClick = { preview = previewId }) { Text("Inspect media") }
                            if (!selected.readOnly) {
                                val options = when {
                                    selected.rights -> listOf("accepted" to "Accept", "rejected" to "Reject")
                                    selected.path == "reports" -> listOf("dismissed" to "Dismiss", "removed" to "Remove")
                                    selected.patch -> listOf("approved" to "Approve", "limited" to "Limit", "removed" to "Remove")
                                    else -> listOf("approved" to "Approve", "removed" to "Remove")
                                }
                                Row {
                                    options.forEach { (value,label) ->
                                        TextButton(enabled = !busy,onClick = { choose(selected,id,value) }) { Text(label) }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    preview?.let { id -> MobsterModeratorPreview(owner,id,onDismiss = { preview = null }) }
    decision?.let { selected ->
        AlertDialog(onDismissRequest = { decision = null },title = { Text("Confirm review decision") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Record " + selected.value + " for this item.")
                    if (selected.queue.patch) {
                        OutlinedTextField(note, { note = it.take(2000) }, label = { Text("Review note") },
                            maxLines = 4)
                        Row {
                            Checkbox(checked = reviewed, onCheckedChange = { reviewed = it })
                            Text("I have independently reviewed the relevant content and evidence.")
                        }
                    }
                }
            },
            confirmButton = { TextButton(enabled = !busy && (!selected.queue.patch || reviewed),onClick = {
                val body = JSONObject().put("decision",selected.value)
                val path = "/moderation/" + selected.queue.path
                val method = if (selected.queue.patch) "PATCH" else "POST"
                if (selected.queue.patch) body.put("reviewNote",note.trim())
                else body.put(selected.queue.idKey,selected.id)
                decision = null
                busy = true
                error = ""
                scope.launch {
                    try {
                        MobsterSession.authenticated(method, if (selected.queue.patch) path + "/" + selected.id else path,
                            body,expectedId = owner)
                        if (MobsterSession.accountId.value == owner) load(selected.queue)
                    } catch (cancelled: CancellationException) { throw cancelled }
                    catch (_: Exception) { error = "Decision not confirmed. Refresh to verify." }
                    finally { busy = false }
                }
            }) { Text("Confirm") } },
            dismissButton = { TextButton(onClick = { decision = null }) { Text("Cancel") } })
    }
}
