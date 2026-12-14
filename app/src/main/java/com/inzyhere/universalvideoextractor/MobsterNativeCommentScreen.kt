package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.MoreHoriz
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

    var parent by remember(owner, post) { mutableStateOf<JSONObject?>(null) }
    var replies by remember(owner, post) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var replyCursor by remember(owner, post) { mutableStateOf<String?>(null) }
    var replying by remember(owner, post) { mutableStateOf(false) }

    suspend fun load(next: String? = null, thread: JSONObject? = null) {
        val path = "/community/comments?postId=" + Uri.encode(post) +
            (thread?.let { "&parentId=" + Uri.encode(it.getString("commentId")) } ?: "") +
            (next?.let { "&cursor=" + Uri.encode(it) } ?: "")
        val result = MobsterSession.authenticated("GET", path, expectedId = owner)
        if (MobsterSession.accountId.value != owner) return
        val array = result.getJSONArray("items")
        val page = List(array.length()) { array.getJSONObject(it) }
        if (thread != null) {
            parent = thread
            replies = if (next == null) page else (replies + page).distinctBy { it.getString("commentId") }
            replyCursor = if (result.isNull("nextCursor")) null else result.getString("nextCursor")
            return
        }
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

    @Composable
    fun Comment(row: JSONObject, child: Boolean = false) {
        val id = row.getString("commentId")
        var menu by remember(id) { mutableStateOf(false) }
        Row(Modifier.fillMaxWidth().padding(start = if (child) 36.dp else 0.dp)) {
            Box(Modifier.size(if (child) 28.dp else 34.dp)) {
                MobsterProfileAvatar(owner, if (row.isNull("avatarAssetId")) null else row.getString("avatarAssetId"))
            }
            Column(Modifier.weight(1f).padding(start = 10.dp)) {
                Text(listOf(row.optString("authorName"), relativePostTime(row.optString("createdAt")))
                    .filter { it.isNotBlank() }.joinToString(" · "), style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text(row.optString("body"), style = MaterialTheme.typography.bodyMedium)
                if (row.optString("state") == "pending") Text("Awaiting review", style = MaterialTheme.typography.labelSmall)
                if (!child && row.optString("state") == "approved") Row {
                    TextButton(enabled = !busy, onClick = {
                        if (parent == row) replying = true
                        else run { load(thread = row); replying = true }
                    }) { Text("Reply") }
                    val count = row.optInt("replyCount")
                    if (count > 0 || parent == row) TextButton(enabled = !busy, onClick = {
                        if (parent == row) {
                            parent = null
                            replying = false
                        } else run { load(thread = row); replying = false }
                    }) { Text(if (parent == row) "Hide replies" else if (count == 1) "1 reply" else "$count replies") }
                }
            }
            Box {
                IconButton(onClick = { menu = true }, enabled = !busy) {
                    Icon(Icons.Outlined.MoreHoriz, "Comment actions")
                }
                DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                    if (row.optString("authorId") == owner)
                        DropdownMenuItem(text = { Text("Delete") }, onClick = { menu = false; remove = id })
                    else DropdownMenuItem(text = { Text("Report") }, onClick = { menu = false; reportComment = id })
                }
            }
        }
    }

    Column(Modifier.fillMaxWidth().fillMaxHeight(.88f).imePadding().padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Text("Post comments", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
            TextButton(enabled = !busy, onClick = { run { parent = null; replying = false; load() } }) { Text("Refresh") }
            TextButton(onClick = onBack) { Text("Close") }
        }
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (message.isNotBlank()) Text(message, style = MaterialTheme.typography.bodySmall)
        if (!busy && rows.isEmpty() && message.isBlank()) Text("No comments yet.")
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            rows.forEach { row ->
                item(key = row.getString("commentId")) { Comment(row) }
                if (parent == row) {
                    items(replies, key = { it.getString("commentId") }) { Comment(it, true) }
                    replyCursor?.let { next ->
                        item { TextButton(enabled = !busy, onClick = { run { load(next, row) } }) { Text("More replies") } }
                    }
                }
            }
            cursor?.let { next ->
                item { TextButton(enabled = !busy, onClick = { run { load(next) } }) { Text("More comments") } }
            }
        }
        if (replying) TextButton(enabled = !busy, onClick = { replying = false }) {
            Text("Replying to ${parent?.optString("authorName")} · Cancel")
        }
        Row(Modifier.fillMaxWidth(), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            OutlinedTextField(draft, { draft = it.take(2000) }, enabled = !busy,
                modifier = Modifier.weight(1f), placeholder = { Text(if (replying) "Reply…" else "Comment…") }, maxLines = 4)
            TextButton(enabled = !busy && draft.isNotBlank(), onClick = {
                val thread = parent.takeIf { replying }
                val body = JSONObject().put("action","create").put("postId",post).put("body",draft.trim())
                    .put("parentId", thread?.getString("commentId"))
                val key = body.toString()
                val submission = pending?.takeIf { it.first == key } ?: (key to UUID.randomUUID().toString())
                pending = submission
                run {
                    val response = MobsterSession.authenticated("POST", "/community/comments",
                        body.put("commentId", submission.second), expectedId = owner)
                    if (MobsterSession.accountId.value == owner) {
                        draft = ""
                        pending = null
                        replying = false
                        message = if (response.optString("state") == "approved") "Comment posted."
                            else "Comment submitted for review."
                        if (thread != null) thread.put("replyCount", thread.optInt("replyCount") + 1)
                        load(thread = thread)
                    }
                }
            }) { Text("Send") }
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
                    if (parent != null && replies.any { it.optString("commentId") == id }) {
                        parent?.let { thread ->
                            thread.put("replyCount", (thread.optInt("replyCount") - 1).coerceAtLeast(0))
                            load(thread = thread)
                        }
                    } else { parent = null; replying = false; load() }
                }
            }) { Text("Delete") } },
            dismissButton = { TextButton(onClick = { remove = null }) { Text("Cancel") } })
    }
}
