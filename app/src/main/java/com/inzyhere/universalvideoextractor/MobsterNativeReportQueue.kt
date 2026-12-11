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

@Composable
internal fun MobsterNativeReportQueue(owner: String, onBack: () -> Unit) {
    val scope = rememberCoroutineScope()
    var rows by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var busy by remember(owner) { mutableStateOf(true) }
    var error by remember(owner) { mutableStateOf("") }
    var decision by remember(owner) { mutableStateOf<Pair<String,String>?>(null) }
    var queue by remember(owner) { mutableStateOf("reports") }
    suspend fun load() {
        val result = MobsterSession.authenticated("GET","/moderation/$queue?limit=25",expectedId = owner)
        if (MobsterSession.accountId.value != owner) return
        val array = result.getJSONArray("items")
        rows = List(array.length()) { array.getJSONObject(it) }
    }
    fun run(action: suspend () -> Unit) {
        if (busy || MobsterSession.accountId.value != owner) return
        busy = true
        error = ""
        scope.launch {
            try { action() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { error = "Moderation access or operation unavailable. Refresh to verify." }
            finally { busy = false }
        }
    }
    LaunchedEffect(owner,queue) {
        busy = true
        rows = emptyList()
        error = ""
        try { load() }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { error = "Moderation access unavailable." }
        finally { busy = false }
    }
    Column(Modifier.fillMaxSize().padding(MobsterSpacing.md),verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(),horizontalArrangement = Arrangement.SpaceBetween) {
            TextButton(onClick = onBack) { Text("Back") }
            TextButton(enabled = !busy,onClick = { run { load() } }) { Text("Refresh") }
        }
        Text("Content moderation",style = MaterialTheme.typography.headlineSmall)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = queue == "reports",onClick = { queue = "reports" },enabled = !busy,label = { Text("Reports") })
            FilterChip(selected = queue == "comments",onClick = { queue = "comments" },enabled = !busy,label = { Text("Pending comments") })
        }
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error,color = MaterialTheme.colorScheme.error)
        if (!busy && error.isBlank() && rows.isEmpty()) Text("No pending items.")
        LazyColumn(Modifier.weight(1f),verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(rows,key = { it.getString(if (queue == "reports") "reportId" else "commentId") }) { row ->
                MobsterGlassSurface(modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp),verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        val isReport = queue == "reports"
                        val id = row.getString(if (isReport) "reportId" else "commentId")
                        if (isReport) {
                            Text(row.optString("reason").replace('_',' '),style = MaterialTheme.typography.titleSmall)
                            Text("Content state: " + row.optString("contentState"))
                            Text("Post: " + row.optString("postType") + " · " + row.optString("postId"))
                        }
                        Text(row.optString("body"))
                        Row {
                            TextButton(enabled = !busy,onClick = { decision = id to if (isReport) "dismissed" else "approved" }) {
                                Text(if (isReport) "Dismiss report" else "Approve")
                            }
                            TextButton(enabled = !busy,onClick = { decision = id to "removed" }) { Text("Remove") }
                        }
                    }
                }
            }
        }
    }
    decision?.let { selected ->
        AlertDialog(onDismissRequest = { decision = null },title = { Text("Confirm decision?") },
            text = { Text("Record " + selected.second + " for this item. Remove withdraws the reported content.") },
            confirmButton = { TextButton(onClick = {
                decision = null
                val route = queue
                run {
                    MobsterSession.authenticated("POST","/moderation/$route",
                        JSONObject().put(if (route == "reports") "reportId" else "commentId",selected.first)
                            .put("decision",selected.second),expectedId = owner)
                    load()
                }
            }) { Text("Confirm") } },
            dismissButton = { TextButton(onClick = { decision = null }) { Text("Cancel") } })
    }
}
