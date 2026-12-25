package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Flag
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.ui.Alignment
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun MobsterReportDialog(owner: String, post: String, comment: String?,
                                gif: JSONObject? = null, onDismiss: () -> Unit) {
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
                if (gif?.optString("provider") == "klipy" && MobsterKlipyClient.available)
                    Text("GIF reports also send the GIF ID, reason and a provider-scoped identifier to KLIPY.",
                        style = MaterialTheme.typography.bodySmall)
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
                        if (MobsterSession.accountId.value == owner) {
                            accepted = true
                            if (gif != null) {
                                try { MobsterKlipyClient.report(owner, gif, body.getString("reason")) }
                                catch (cancelled: CancellationException) { throw cancelled }
                                catch (_: Exception) { /* Mobster report remains recorded. */ }
                            }
                        }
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
                               val readOnly: Boolean = false, val musicOffline: Boolean = false)
private data class ReviewDecision(val queue: ReviewQueue, val id: String, val value: String,
                                  val contentId: String = "", val reviewedGif: JSONObject? = null)
private val contentQueues = listOf(
    ReviewQueue("reports", "Reports", "reportId"),
    ReviewQueue("comments", "Pending comments", "commentId"),
    ReviewQueue("live-chat", "Live chat", "messageId"),
    ReviewQueue("live-chat-reports", "Live chat reports", "reportId"),
    ReviewQueue("social-posts", "Pending posts", "postId", patch = true),
    ReviewQueue("catalogue-assets", "Media review", "contentId", patch = true),
    ReviewQueue("safety", "Safety scan status", "contentId", readOnly = true)
)
private val rightsQueues = listOf(
    ReviewQueue("rights-declarations", "Post rights", "declarationId", rights = true, patch = true),
    ReviewQueue("asset-rights-declarations", "Media rights", "declarationId", rights = true, patch = true)
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterNativeReportQueue(owner: String, onBack: () -> Unit) {
    val scope = rememberCoroutineScope()
    var available by remember(owner) { mutableStateOf<List<ReviewQueue>>(emptyList()) }
    var queue by remember(owner) { mutableStateOf<ReviewQueue?>(null) }
    var rows by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var busy by remember(owner) { mutableStateOf(true) }
    var error by remember(owner) { mutableStateOf("") }
    var decision by remember(owner) { mutableStateOf<ReviewDecision?>(null) }
    var reviewRow by remember(owner) { mutableStateOf<String?>(null) }
    var note by remember(owner) { mutableStateOf("") }
    var reviewed by remember(owner) { mutableStateOf(false) }
    var gifLoaded by remember(owner) { mutableStateOf(false) }
    var menu by remember(owner) { mutableStateOf(false) }
    var revision by remember(owner) { mutableIntStateOf(0) }
    var preview by remember(owner) { mutableStateOf<String?>(null) }
    var gifPreview by remember(owner) { mutableStateOf<JSONObject?>(null) }
    val gifLoader = rememberCommentGifLoader()
    var commentPreview by remember(owner) { mutableStateOf<Pair<String,String?>?>(null) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val account by MobsterSession.accountId.collectAsState()
    var resumed by remember(lifecycle) { mutableStateOf(lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) }
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, _ ->
            resumed = lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    if (account != owner) {
        Text("Moderation session changed.")
        return
    }
    // Only the Live queue polls. Preserve the existing manual workflow elsewhere.
    LaunchedEffect(owner, queue, resumed) {
        if (queue?.path in setOf("live-chat","live-chat-reports") && resumed) {
            while (true) {
                delay(10_000L)
                if (!busy && decision == null && reviewRow == null && !menu && error.isBlank()) {
                    busy = true
                    revision++
                }
            }
        }
    }

    suspend fun load(selected: ReviewQueue) {
        val path = if (selected.musicOffline) "/music/download-policies/pending" else "/moderation/" + selected.path + "?limit=25"
        val result = MobsterSession.authenticated("GET", path, expectedId = owner)
        currentCoroutineContext().ensureActive()
        if (MobsterSession.accountId.value != owner) return
        val array = result.getJSONArray("items")
        require(array.length() <= 50)
        rows = List(array.length()) { array.getJSONObject(it) }.filter {
            it.optString("creatorId") != owner && (selected.path !in setOf("live-chat","live-chat-reports") || it.optString("authorId") != owner)
        }.distinctBy { it.getString(selected.idKey) }
    }
    LaunchedEffect(owner, revision, resumed) {
        if (!resumed) {
            rows = emptyList()
            decision = null
            reviewRow = null
            commentPreview = null
            gifPreview = null
            gifLoaded = false
            reviewed = false
            busy = false
            return@LaunchedEffect
        }
        busy = true
        error = ""
        rows = emptyList()
        try {
            val access = MobsterSession.authenticated("GET", "/moderation/access", expectedId = owner)
            currentCoroutineContext().ensureActive()
            if (MobsterSession.accountId.value == owner) {
                available = (if (access.optBoolean("content")) contentQueues else emptyList()) +
                    (if (access.optBoolean("rights")) rightsQueues else emptyList()) +
                    (if (access.optBoolean("rights") && access.optBoolean("musicOfflineReview"))
                        listOf(ReviewQueue("music-offline", "Music download rights", "permissionId", rights = true, musicOffline = true))
                    else emptyList())
                val selected = queue?.takeIf { it in available } ?: available.firstOrNull()
                queue = selected
                if (selected == null) error = "No moderation permissions."
                else load(selected)
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { rows = emptyList(); error = "Moderation access or queue unavailable." }
        finally { busy = false }
    }

    fun choose(selected: ReviewQueue, id: String, value: String, contentId: String = "", gif: JSONObject? = null) {
        note = ""
        reviewed = false
        gifLoaded = false
        val directGif = gif?.takeIf { selected.path == "comments" && value == "approved" && it.optString("provider") == "klipy" }
        reviewRow = null
        decision = ReviewDecision(selected, id, value, contentId, directGif)
    }

    Column(Modifier.fillMaxSize().padding(MobsterSpacing.md),verticalArrangement = Arrangement.spacedBy(8.dp)) {
        MobsterV3SocialHeader("Moderation queue", onBack, trailing = {
            IconButton(enabled = !busy, onClick = { busy = true; revision++ }) { Icon(Icons.Outlined.Refresh, "Refresh") }
        })
        Box {
            FilledTonalButton(enabled = !busy && available.isNotEmpty(), onClick = { menu = true }) {
                Text(queue?.label ?: "Select queue")
            }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                available.forEach { selected ->
                    DropdownMenuItem(text = { Text(selected.label) }, onClick = {
                        menu = false
                        if (queue != selected) { reviewRow = null; queue = selected; busy = true; rows = emptyList(); revision++ }
                    })
                }
            }
        }
        if (queue?.path == "live-chat") Text("Live messages require independent review. Active rooms first; refreshes every 10 seconds while open.",
            style = MaterialTheme.typography.bodySmall)
        if (queue?.readOnly == true) Text("Read-only scanner status. Safety clearance is controlled by the scanning worker, not this dashboard.")
        if (queue?.path == "catalogue-assets") Text("Preview is available only for verified, safety-clean media. Independently inspect the asset before approving.")
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error,color = MaterialTheme.colorScheme.error)
        if (!busy && error.isBlank() && rows.isEmpty()) Text("No reviewable items.")
        queue?.let { selected ->
            LazyColumn(Modifier.weight(1f),verticalArrangement = Arrangement.spacedBy(8.dp)) {
                items(rows,key = { it.getString(selected.idKey) }) { row ->
                    val id = row.getString(selected.idKey)
                    val title = row.optString("title").ifBlank {
                        if (selected.path == "reports") {
                            if (row.optString("commentId").isNotBlank() && !row.isNull("commentId")) "Reported comment"
                            else "Reported post"
                        } else selected.label
                    }
                    MobsterListRow(Icons.Outlined.Flag, title, subtitle =
                        if (selected.readOnly) row.optString("scanJobState").ifBlank { "Status" }
                        else row.optString("contentState").takeIf { it.isNotBlank() && it != "null" } ?: "Pending review",
                        trailing = {
                            TextButton(enabled = !busy && resumed, onClick = { reviewRow = id }) {
                                Text(if (selected.readOnly) "Inspect" else "Review")
                            }
                        })
                    if (reviewRow == id) ModalBottomSheet(onDismissRequest = { reviewRow = null },
                        containerColor = MaterialTheme.colorScheme.surface.copy(alpha = .96f)) {
                        Column(Modifier.fillMaxWidth().fillMaxHeight(.74f).verticalScroll(rememberScrollState())
                            .navigationBarsPadding().padding(horizontal = 16.dp, vertical = 8.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text(title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
                            listOf("creatorUsername" to "Creator", "postType" to "Post type", "mediaType" to "Media",
                                "reason" to "Reason", "rightsBasis" to "Rights basis", "rightsDetail" to "Rights details",
                                "rightsState" to "Rights", "safetyState" to "Safety", "availabilityState" to "Availability",
                                "contentState" to "Content state", "postId" to "Post ID", "contentId" to "Asset ID",
                                "attachmentContentId" to "Attachment ID", "mimeType" to "MIME",
                                "roomId" to "Live room", "authorName" to "Author", "createdAt" to "Submitted",
                                "evidence" to "Offline distribution evidence", "sha256" to "Verified audio SHA-256",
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
                            val commentId = row.optString("commentId").takeIf { it.isNotBlank() && it != "null" }
                            if (selected.path in setOf("comments","reports") && commentId != null &&
                                !row.isNull("attachmentId") && row.optString("attachmentId").isNotBlank()) {
                                TextButton(enabled = !busy && resumed, onClick = {
                                    commentPreview = commentId to id.takeIf { selected.path == "reports" }
                                }) { Text("Inspect attachment") }
                            }
                            row.optJSONObject("gif")?.let { gif ->
                                TextButton(enabled = !busy && resumed, onClick = { gifPreview = gif }) {
                                    Text("Inspect GIF")
                                }
                            }
                            if (!selected.readOnly) {
                                val options = when {
                                    selected.musicOffline -> listOf("approve" to "Approve downloads", "reject" to "Reject")
                                    selected.rights -> listOf("accepted" to "Accept", "rejected" to "Reject")
                                    selected.path in setOf("reports","live-chat-reports") -> listOf("dismissed" to "Dismiss", "removed" to "Remove")
                                    selected.path == "live-chat" && !row.optBoolean("canApprove") -> listOf("removed" to "Remove")
                                    selected.patch -> listOf("approved" to "Approve", "limited" to "Limit", "removed" to "Remove")
                                    else -> listOf("approved" to "Approve", "removed" to "Remove")
                                }
                                Row {
                                    options.forEach { (value,label) ->
                                        TextButton(enabled = !busy && resumed,onClick = { choose(selected,id,value,row.optString("contentId"),row.optJSONObject("gif")) }) { Text(label) }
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
    commentPreview?.let { (id, reportId) ->
        MobsterModeratorCommentPreview(owner,id,reportId,onDismiss = { commentPreview = null })
    }
    gifPreview?.let { gif ->
        AlertDialog(onDismissRequest = { gifPreview = null }, title = { Text("Comment GIF") },
            text = { Column { MobsterCommentGifReference(owner, gif, gifLoader) } },
            confirmButton = { TextButton(onClick = { gifPreview = null }) { Text("Close") } })
    }
    decision?.let { selected ->
        AlertDialog(onDismissRequest = { decision = null },title = { Text("Confirm review decision") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Record " + selected.value + " for this item.")
                    selected.reviewedGif?.let { gif ->
                        MobsterCommentGifReference(owner, gif, gifLoader, onLoaded = { gifLoaded = true })
                        Row {
                            Checkbox(checked = reviewed, onCheckedChange = { reviewed = it }, enabled = gifLoaded)
                            Text("I independently inspected this exact GIF and approve its content.")
                        }
                    }
                    if (selected.queue.patch || selected.queue.musicOffline) {
                        if (selected.queue.musicOffline) Text("Approve only if the evidence authorizes permanent offline copies for signed-in listeners, not just streaming.")
                        OutlinedTextField(note, { note = it.take(2000) }, label = { Text("Review note") },
                            maxLines = 4)
                        Row {
                            Checkbox(checked = reviewed, onCheckedChange = { reviewed = it })
                            Text("I have independently reviewed the relevant content and evidence.")
                        }
                    }
                }
            },
            confirmButton = { TextButton(enabled = !busy && resumed &&
                (!(selected.queue.patch || selected.queue.musicOffline) || reviewed) &&
                (selected.reviewedGif == null || (gifLoaded && reviewed)) &&
                (!selected.queue.musicOffline || note.isNotBlank()),onClick = {
                val body = if (selected.queue.musicOffline) JSONObject()
                    .put("action",selected.value).put("permissionId",selected.id).put("reviewNote",note.trim())
                    else JSONObject().put("decision",selected.value)
                val path = if (selected.queue.musicOffline) "/music/tracks/" + selected.contentId + "/download-policy"
                    else "/moderation/" + selected.queue.path
                val method = if (selected.queue.patch) "PATCH" else "POST"
                if (selected.queue.patch) body.put("reviewNote",note.trim())
                else if (!selected.queue.musicOffline) body.put(selected.queue.idKey,selected.id)
                selected.reviewedGif?.let { body.put("reviewedGif", JSONObject()
                    .put("provider", it.getString("provider")).put("id", it.getString("id"))) }
                decision = null
                busy = true
                error = ""
                scope.launch {
                    try {
                        MobsterSession.authenticated(method, if (selected.queue.patch) path + "/" + selected.id else path,
                            body,expectedId = owner)
                        currentCoroutineContext().ensureActive()
                        if (MobsterSession.accountId.value == owner && lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) load(selected.queue)
                    } catch (cancelled: CancellationException) { throw cancelled }
                    catch (_: Exception) { rows = emptyList(); error = "Decision not confirmed. Refresh to verify." }
                    finally { busy = false }
                }
            }) { Text("Confirm") } },
            dismissButton = { TextButton(onClick = { decision = null }) { Text("Cancel") } })
    }
}
