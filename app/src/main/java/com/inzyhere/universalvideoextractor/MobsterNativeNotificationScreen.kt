package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun MobsterNativeNotificationScreen(owner: String, onBack: () -> Unit) {
    val scope = rememberCoroutineScope()
    val revision = MobsterRealtimeRevision(owner,"notifications","relationships","content","comments")
    var items by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var cursor by remember(owner) { mutableStateOf<String?>(null) }
    var busy by remember(owner) { mutableStateOf(true) }
    var error by remember(owner) { mutableStateOf("") }
    var loaded by remember(owner) { mutableStateOf(false) }
    var showPreferences by remember(owner) { mutableStateOf(false) }

    suspend fun load(next: String? = null) {
        val path = "/me/notifications?limit=20" + (next?.let { "&cursor=" + Uri.encode(it) } ?: "")
        val result = MobsterSession.authenticated("GET", path, expectedId = owner)
        val rows = result.getJSONArray("items")
        if (MobsterSession.accountId.value != owner) return
        val incoming = List(rows.length()) { rows.getJSONObject(it) }
        items = if (next == null) incoming else (items + incoming).distinctBy { it.getString("id") }
        cursor = result.optString("nextCursor").takeIf { !result.isNull("nextCursor") && it.isNotBlank() && it != next }
        loaded = true
    }

    LaunchedEffect(owner) {
        try { load(); error="" }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { error = "Could not load notifications." }
        finally { busy = false }
    }

    fun run(action: suspend () -> Unit) {
        if (busy || MobsterSession.accountId.value != owner) return
        busy = true
        error = ""
        scope.launch {
            try { action() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { error = "Could not update notifications. Refresh and try again." }
            finally { busy = false }
        }
    }

    MobsterRealtimeRefresh(owner,revision,busy) { run { load() } }

    fun update(id: String, action: String) = run {
        MobsterSession.authenticated("POST", "/me/notifications",
            JSONObject().put("id", id).put("action", action), expectedId = owner)
        load()
    }

    if (showPreferences) MobsterNotificationPreferencesDialog(owner,onDismiss={showPreferences=false},onSaved={
        showPreferences=false
        run { load() }
    })
    Column(Modifier.fillMaxSize().padding(MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            MobsterBackAction(onBack)
            Row {
                IconButton(enabled=!busy,onClick={showPreferences=true}) {
                    Icon(Icons.Outlined.Settings,"Notification preferences")
                }
                TextButton(enabled = !busy, onClick = { run { load() } }) { Text("Refresh") }
            }
        }
        Text("Notifications", style = MaterialTheme.typography.headlineSmall)
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
        if (loaded && !busy && error.isBlank() && items.isEmpty()) Text("No new activity.")
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(items, key = { it.getString("id") }) { entry ->
                val read = entry.optBoolean("read")
                MobsterGlassSurface(modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        val actorName = entry.optString("actorName", "Mobster member")
                        val kind = entry.optString("kind")
                        MobsterListRow(
                            icon = when (kind) {
                                "new_follower" -> Icons.Outlined.PersonAdd
                                "post_like" -> Icons.Outlined.ThumbUp
                                "post_comment", "comment_reply" -> Icons.Outlined.ChatBubbleOutline
                                else -> Icons.Outlined.Notifications
                            },
                            title = when (kind) {
                                "new_follower" -> actorName + " followed you."
                                "post_like" -> actorName + " liked your post."
                                "post_comment" -> actorName + " commented on your post."
                                "comment_reply" -> actorName + " replied to your comment."
                                else -> "New account activity."
                            },
                            subtitle = entry.optString("createdAt").take(10),
                            highlighted = !read
                        )
                        Row {
                            TextButton(enabled = !busy, onClick = {
                                update(entry.getString("id"), if (read) "unread" else "read")
                            }) { Text(if (read) "Mark unread" else "Mark read") }
                            TextButton(enabled = !busy, onClick = { update(entry.getString("id"), "dismiss") }) {
                                Text("Dismiss")
                            }
                        }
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
}


@Composable
private fun MobsterNotificationPreferencesDialog(owner:String,onDismiss:()->Unit,onSaved:()->Unit) {
    val scope=rememberCoroutineScope()
    val categories=remember { linkedMapOf("likes" to "Likes","comments" to "Comments",
        "replies" to "Replies","followers" to "New followers") }
    var baseline by remember(owner) { mutableStateOf<Map<String,Boolean>?>(null) }
    var choices by remember(owner) { mutableStateOf<Map<String,Boolean>>(emptyMap()) }
    var busy by remember(owner) { mutableStateOf(true) }
    var error by remember(owner) { mutableStateOf("") }
    var retry by remember(owner) { mutableIntStateOf(0) }
    val account by MobsterSession.accountId.collectAsState()
    LaunchedEffect(account) { if(account!=owner) onDismiss() }
    LaunchedEffect(owner,retry) {
        busy=true
        error=""
        try {
            val response=MobsterSession.authenticated("GET","/me/notifications/preferences",expectedId=owner)
            if(MobsterSession.accountId.value!=owner) return@LaunchedEffect
            val loaded=categories.keys.associateWith { response.getBoolean(it) }
            baseline=loaded
            choices=loaded
        } catch(cancelled:CancellationException) { throw cancelled }
        catch(_:Exception) { error="Could not load preferences." }
        finally { busy=false }
    }
    AlertDialog(onDismissRequest={if(!busy) onDismiss()},
        title={Text("Notification preferences")},
        text={
            Column(verticalArrangement=Arrangement.spacedBy(8.dp)) {
                if(busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if(baseline!=null) {
                    Text("Choose which activity appears in your inbox.",style=MaterialTheme.typography.bodySmall)
                    categories.forEach { (key,label) ->
                        Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.SpaceBetween,
                            verticalAlignment=androidx.compose.ui.Alignment.CenterVertically) {
                            Text(label,Modifier.weight(1f))
                            Switch(checked=choices[key]==true,enabled=!busy,onCheckedChange={
                                choices=choices+(key to it)
                            })
                        }
                    }
                }
                if(error.isNotBlank()) Text(error,color=MaterialTheme.colorScheme.error)
                if(baseline==null && !busy) TextButton(onClick={retry++}) { Text("Retry") }
            }
        },
        confirmButton={
            TextButton(enabled=!busy && baseline!=null && choices!=baseline,onClick={
                val original=baseline ?: return@TextButton
                val patch=JSONObject()
                choices.forEach { (key,value) -> if(original[key]!=value) patch.put(key,value) }
                busy=true
                error=""
                scope.launch {
                    try {
                        MobsterSession.authenticated("POST","/me/notifications/preferences",patch,expectedId=owner)
                        if(MobsterSession.accountId.value==owner) onSaved()
                    } catch(cancelled:CancellationException) { throw cancelled }
                    catch(_:Exception) { error="Could not confirm changes. Retry." }
                    finally { busy=false }
                }
            }) { Text("Save") }
        },
        dismissButton={TextButton(enabled=!busy,onClick=onDismiss) { Text("Cancel") }})
}
