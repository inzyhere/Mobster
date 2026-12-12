package com.inzyhere.universalvideoextractor

import android.net.Uri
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
import java.util.UUID

@Composable
internal fun MobsterNativeCommentScreen(owner: String, post: String, onBack: () -> Unit) {
    val scope = rememberCoroutineScope()
    var reportComment by remember(owner,post) { mutableStateOf<String?>(null) }
    var rows by remember(owner, post) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var cursor by remember(owner, post) { mutableStateOf<String?>(null) }
    var busy by remember(owner, post) { mutableStateOf(true) }
    var message by remember(owner, post) { mutableStateOf("") }
    var draft by remember(owner, post) { mutableStateOf("") }
    var pending by remember(owner, post) { mutableStateOf<Pair<String,String>?>(null) }
    var remove by remember(owner, post) { mutableStateOf<String?>(null) }

    suspend fun load(next: String? = null) {
        val path = "/community/comments?postId=" + Uri.encode(post) +
            (next?.let { "&cursor=" + Uri.encode(it) } ?: "")
        val result = MobsterSession.authenticated("GET", path, expectedId = owner)
        if (MobsterSession.accountId.value != owner) return
        val array = result.getJSONArray("items")
        val page = List(array.length()) { array.getJSONObject(it) }
        rows = if (next == null) page else (rows + page).distinctBy { it.getString("commentId") }
        cursor = if (result.isNull("nextCursor")) null else result.getString("nextCursor")
    }

    fun run(action: suspend () -> Unit) {
        if (busy || MobsterSession.accountId.value != owner) return
        busy = true
        message = ""
        scope.launch {
            try { action() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { message = "Could not confirm the operation. Refresh or retry." }
            finally { busy = false }
        }
    }
    LaunchedEffect(owner, post) {
        try { load() }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { message = "Could not load comments." }
        finally { busy = false }
    }

    Column(Modifier.fillMaxSize().padding(MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            TextButton(onClick = onBack) { Text("Back") }
            TextButton(enabled = !busy, onClick = { run { load() } }) { Text("Refresh") }
        }
        Text("Comments", style = MaterialTheme.typography.headlineSmall)
        OutlinedTextField(draft, { draft = it.take(2000) }, enabled = !busy,
            modifier = Modifier.fillMaxWidth(), label = { Text("Write a comment") }, maxLines = 4)
        Button(enabled = !busy && draft.isNotBlank(), onClick = {
            val text = draft.trim()
            val submission = pending?.takeIf { it.first == text } ?: (text to UUID.randomUUID().toString())
            pending = submission
            run {
                val response = MobsterSession.authenticated("POST", "/community/comments",
                    JSONObject().put("action","create").put("postId",post)
                        .put("commentId",submission.second).put("body",submission.first), expectedId = owner)
                if (MobsterSession.accountId.value == owner) {
                    draft = ""
                    pending = null
                    message = if (response.optString("state") == "approved") "Comment posted."
                        else "Comment submitted for review."
                    load()
                }
            }
        }) { Text("Submit") }
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (message.isNotBlank()) Text(message, style = MaterialTheme.typography.bodySmall)
        if (!busy && rows.isEmpty() && message.isBlank()) Text("No comments yet.")
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(rows, key = { it.getString("commentId") }) { row ->
                MobsterGlassSurface(modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp)) {
                        Text(row.optString("authorName"), style = MaterialTheme.typography.titleSmall)
                        Text(row.optString("body"))
                        if (row.optString("state") == "pending") Text("Awaiting review",
                            style = MaterialTheme.typography.labelSmall)
                        if (row.optString("authorId") == owner)
                            TextButton(enabled = !busy, onClick = { remove = row.getString("commentId") }) {
                                Text("Delete")
                            }
                        else if (row.optString("state") == "approved")
                            TextButton(enabled = !busy, onClick = { reportComment = row.getString("commentId") }) { Text("Report") }
                    }
                }
            }
            if (cursor != null) item {
                TextButton(enabled = !busy, onClick = {
                    val next = cursor ?: return@TextButton
                    run { load(next) }
                }) { Text("Load more") }
            }
        }
    }
    reportComment?.let { id -> MobsterReportDialog(owner,post,id,onDismiss = { reportComment = null }) }
    remove?.let { id ->
        AlertDialog(onDismissRequest = { remove = null }, title = { Text("Delete comment?") },
            text = { Text("Your comment will be removed from this post.") },
            confirmButton = { TextButton(onClick = {
                remove = null
                run {
                    MobsterSession.authenticated("POST", "/community/comments",
                        JSONObject().put("action","remove").put("commentId",id), expectedId = owner)
                    load()
                }
            }) { Text("Delete") } },
            dismissButton = { TextButton(onClick = { remove = null }) { Text("Cancel") } })
    }
}
