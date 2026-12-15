package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.activity.compose.BackHandler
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
internal fun MobsterNativePublicProfile(owner: String, target: String, onBack: () -> Unit) {
    var list by remember(owner, target) { mutableStateOf<String?>(null) }
    list?.let { kind ->
        BackHandler { list = null }
        key(kind) {
            if (kind == "posts") MobsterNativeCommunityScreen(owner, onBack = { list = null }, creatorId = target)
            else if (kind == "assets") MobsterNativeCreatorAssets(owner, target, onBack = { list = null })
            else MobsterNativeRelationshipsScreen(owner, target, kind, onBack = { list = null })
        }
        return
    }
    val scope = rememberCoroutineScope()
    var profile by remember(owner, target) { mutableStateOf<JSONObject?>(null) }
    var busy by remember(owner, target) { mutableStateOf(true) }
    var error by remember(owner, target) { mutableStateOf("") }
    var confirm by remember(owner, target) { mutableStateOf(false) }

    suspend fun load() {
        val result = MobsterSession.authenticated("GET", "/community/profiles/" + Uri.encode(target), expectedId = owner)
        if (MobsterSession.accountId.value == owner) profile = result
    }
    val remoteRevision=MobsterRealtimeRevision(owner,"relationships","profile")
    var remoteReload by remember(owner,target) { mutableIntStateOf(0) }
    MobsterRealtimeRefresh(owner,remoteRevision,busy) { remoteReload++ }
    LaunchedEffect(owner, target,remoteReload) {
        busy=true
        try { load() }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { error = "Profile unavailable." }
        finally { busy = false }
    }
    fun run(action: suspend () -> Unit) {
        if (busy || MobsterSession.accountId.value != owner) return
        busy = true
        error = ""
        scope.launch {
            try { action() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { error = "Could not confirm the action. Refresh and retry." }
            finally { busy = false }
        }
    }
    Column(Modifier.fillMaxSize().padding(MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            TextButton(onClick = onBack) { Text("Back") }
            TextButton(enabled = !busy, onClick = { run { profile = null; load() } }) { Text("Refresh") }
        }
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
        profile?.let { value ->
            MobsterProfileAvatar(owner, value.optString("avatarAssetId").takeIf { it != "null" && it.isNotBlank() })
            Text(value.optString("displayName"), style = MaterialTheme.typography.headlineSmall)
            value.optString("username").takeIf { it.isNotBlank() }?.let { Text("@" + it) }
            Text(value.optString("bio"))
            OutlinedButton(enabled = !busy, onClick = { list = "posts" }) { Text("Published posts") }
            OutlinedButton(enabled = !busy, onClick = { list = "assets" }) { Text("Creator media") }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(enabled = !busy, onClick = { list = "followers" }) { Text("Followers") }
                OutlinedButton(enabled = !busy, onClick = { list = "following" }) { Text("Following") }
            }
            if (owner != target) {
                val following = value.optBoolean("following")
                Button(enabled = !busy, onClick = {
                    run {
                        val result = MobsterSession.authenticated("POST", "/me/follow",
                            JSONObject().put("targetId",target).put("following",!following), expectedId = owner)
                        if (MobsterSession.accountId.value == owner)
                            profile = JSONObject(value.toString()).put("following",result.getBoolean("following"))
                    }
                }) { Text(if (following) "Unfollow" else "Follow") }
                TextButton(enabled = !busy, onClick = { confirm = true }) { Text("Block account") }
            }
        }
    }
    if (confirm) AlertDialog(onDismissRequest = { confirm = false },
        title = { Text("Block this account?") },
        text = { Text("Existing follows in both directions will be removed. Blocked accounts can be managed from Me.") },
        confirmButton = { TextButton(onClick = {
            confirm = false
            run {
                MobsterSession.authenticated("POST","/me/block",
                    JSONObject().put("targetId",target).put("blocked",true), expectedId = owner)
                if (MobsterSession.accountId.value == owner) onBack()
            }
        }) { Text("Block") } },
        dismissButton = { TextButton(onClick = { confirm = false }) { Text("Cancel") } })
}

@Composable
internal fun MobsterNativeRelationshipsScreen(owner: String, target: String, kind: String, onBack: () -> Unit) {
    // A dialog keeps nested profile navigation bounded instead of recursively
    // building an unbounded stack of composables.
    val scope = rememberCoroutineScope()
    var rows by remember(owner,target,kind) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var cursor by remember(owner,target,kind) { mutableStateOf<String?>(null) }
    var busy by remember(owner,target,kind) { mutableStateOf(true) }
    var loaded by remember(owner,target,kind) { mutableStateOf(false) }
    var error by remember(owner,target,kind) { mutableStateOf("") }
    var selected by remember(owner,target,kind) { mutableStateOf<JSONObject?>(null) }
    suspend fun load(next: String? = null) {
        val route = if (kind == "blocked") "/me/blocked" else "/community/profiles/" + Uri.encode(target) + "/" + kind
        val result = MobsterSession.authenticated("GET", route + "?limit=30" +
            (next?.let { "&cursor=" + Uri.encode(it) } ?: ""), expectedId = owner)
        if (MobsterSession.accountId.value != owner) return
        val array = result.getJSONArray("items")
        val page = List(array.length()) { array.getJSONObject(it) }
        rows = if (next == null) page else (rows + page).distinctBy { it.getString("accountId") }
        cursor = if (result.isNull("nextCursor")) null else result.getString("nextCursor")
        loaded = true
    }
    val remoteRevision=MobsterRealtimeRevision(owner,"relationships")
    var remoteReload by remember(owner,target) { mutableIntStateOf(0) }
    MobsterRealtimeRefresh(owner,remoteRevision,busy) { remoteReload++ }
    LaunchedEffect(owner,target,kind,remoteReload) {
        busy=true
        try { load() }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { error = "Could not load accounts." }
        finally { busy = false }
    }
    fun run(action: suspend () -> Unit) {
        if (busy || MobsterSession.accountId.value != owner) return
        busy = true
        error = ""
        scope.launch {
            try { action() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { error = "Could not confirm the action. Refresh and retry." }
            finally { busy = false }
        }
    }
    Column(Modifier.fillMaxSize().padding(MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            TextButton(onClick = onBack) { Text("Back") }
            TextButton(enabled = !busy, onClick = { run { load() } }) { Text("Refresh") }
        }
        Text(when(kind) { "blocked" -> "Blocked accounts"; "followers" -> "Followers"; else -> "Following" },
            style = MaterialTheme.typography.headlineSmall)
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
        if (loaded && !busy && error.isBlank() && rows.isEmpty()) Text("No accounts.")
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(rows, key = { it.getString("accountId") }) { row ->
                MobsterGlassSurface(modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp)) {
                        Text(row.optString("displayName"), style = MaterialTheme.typography.titleSmall)
                        row.optString("username").takeIf { it.isNotBlank() }?.let { Text("@" + it) }
                        if (kind == "blocked") TextButton(enabled = !busy, onClick = { selected = row }) { Text("Unblock") }
                    }
                }
            }
            if (cursor != null) item {
                TextButton(enabled = !busy, onClick = { val next = cursor ?: return@TextButton; run { load(next) } }) {
                    Text("Load more")
                }
            }
        }
    }
    selected?.let { row ->
        AlertDialog(onDismissRequest = { selected = null }, title = { Text("Unblock account?") },
            text = { Text("Previous follows will not be restored.") },
            confirmButton = { TextButton(onClick = {
                selected = null
                run {
                    MobsterSession.authenticated("POST", "/me/block",
                        JSONObject().put("targetId",row.getString("accountId")).put("blocked",false), expectedId = owner)
                    load()
                }
            }) { Text("Unblock") } },
            dismissButton = { TextButton(onClick = { selected = null }) { Text("Cancel") } })
    }
}
