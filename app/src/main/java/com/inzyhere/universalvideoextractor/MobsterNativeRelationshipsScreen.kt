package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.ui.Alignment
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun MobsterNativePublicProfile(owner: String, target: String, onBack: () -> Unit) {
    var list by rememberSaveable(owner, target) { mutableStateOf<String?>(null) }
    var contentTab by rememberSaveable(owner, target) { mutableStateOf("posts") }
    var contentRows by remember(owner, target, contentTab) { mutableStateOf<List<NativePost>>(emptyList()) }
    var contentCursor by remember(owner, target, contentTab) { mutableStateOf<String?>(null) }
    var contentBusy by remember(owner, target, contentTab) { mutableStateOf(true) }
    var contentError by remember(owner, target, contentTab) { mutableStateOf("") }
    var openPost by remember(owner, target) { mutableStateOf<NativePost?>(null) }
    val gridState = rememberLazyGridState()
    val scope = rememberCoroutineScope()
    var profile by remember(owner, target) { mutableStateOf<JSONObject?>(null) }
    var busy by remember(owner, target) { mutableStateOf(true) }
    var error by remember(owner, target) { mutableStateOf("") }
    var confirm by remember(owner, target) { mutableStateOf(false) }

    openPost?.let { post ->
        BackHandler { openPost = null }
        Column(Modifier.fillMaxSize().padding(horizontal = 12.dp)) {
            MobsterV3SocialHeader("", onBack = { openPost = null }, close = true)
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState())) {
                NativePostCard(owner, post) { openPost = null }
            }
        }
        return
    }
    list?.let { kind ->
        BackHandler { list = null }
        key(kind) {
            if (kind == "posts") MobsterNativeCommunityScreen(owner, onBack = { list = null }, creatorId = target)
            else if (kind == "assets") MobsterNativeCreatorAssets(owner, target, onBack = { list = null })
            else MobsterNativeRelationshipsScreen(owner, target, kind, onBack = { list = null })
        }
        return
    }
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
    suspend fun loadContent(next: String? = null) {
        val selected = contentTab
        val result = MobsterSession.authenticated("GET", "/community/profiles/" + Uri.encode(target) + "/" + selected +
            "?limit=20" + (next?.let { "&cursor=" + Uri.encode(it) } ?: ""), expectedId = owner)
        if (MobsterSession.accountId.value != owner || selected != contentTab) return
        val items = result.getJSONArray("items")
        val incoming = List(items.length()) { items.getJSONObject(it) }.mapNotNull {
            runCatching {
                NativePost(if (selected == "assets") JSONObject(it.toString()).put("creatorId", target) else it)
            }.getOrNull()
        }
        contentRows = if (next == null) incoming else (contentRows + incoming).distinctBy { it.id }
        contentCursor = result.optString("nextCursor").takeIf { !result.isNull("nextCursor") && it.isNotBlank() && it != next }
    }
    LaunchedEffect(owner, target, contentTab, remoteReload) {
        contentBusy = true
        contentError = ""
        try { loadContent() }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { contentError = "Could not load creator media." }
        finally { contentBusy = false }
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
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        var menu by remember(owner, target) { mutableStateOf(false) }
        val handle = profile?.optString("username").orEmpty().takeUnless { it == "null" || it.startsWith("m_") }.orEmpty()
        MobsterV3SocialHeader(if (handle.isNotBlank()) "@$handle" else profile?.optString("displayName").orEmpty().ifBlank { "Profile" },
            onBack, trailing = {
                Box {
                    IconButton(enabled = !busy, onClick = { menu = true }) { Icon(Icons.Outlined.MoreVert, "Profile options") }
                    DropdownMenu(menu, onDismissRequest = { menu = false }) {
                        DropdownMenuItem(text = { Text("Refresh") }, onClick = { menu = false; remoteReload++ })
                        if (owner != target) DropdownMenuItem(text = { Text("Block account") }, onClick = { menu = false; confirm = true })
                    }
                }
            })
        if (busy || contentBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
        if (contentError.isNotBlank()) TextButton(onClick = { remoteReload++ }) { Text("$contentError Retry") }
        MobsterProfileMediaGrid(owner, gridState, contentRows, modifier = Modifier.weight(1f),
            header = {
                profile?.let { value ->
                    val avatar = value.optString("avatarAssetId").takeIf { it != "null" && it.isNotBlank() }
                    MobsterProfileIdentity(owner, value, value.optString("displayName"), handle, avatar,
                        onStat = { field -> list = when(field) {
                            "followerCount" -> "followers"
                            "followingCount" -> "following"
                            else -> "posts"
                        } }) {
                        if (owner != target) {
                            val following = value.optBoolean("following")
                            FilledTonalButton(enabled = !busy, onClick = {
                                run {
                                    val result = MobsterSession.authenticated("POST", "/me/follow",
                                        JSONObject().put("targetId",target).put("following",!following), expectedId = owner)
                                    if (MobsterSession.accountId.value == owner)
                                        profile = JSONObject(value.toString()).put("following",result.getBoolean("following"))
                                }
                            }) { Text(if (following) "Unfollow" else "Follow") }
                        }
                    }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
                        MobsterUnderlineTab("Posts", contentTab == "posts") { contentTab = "posts" }
                        MobsterUnderlineTab("Creator media", contentTab == "assets") { contentTab = "assets" }
                    }
                }
                if (!contentBusy && contentError.isBlank() && contentRows.isEmpty()) Text("No published media.",
                    style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            },
            footer = if (contentCursor != null) ({
                TextButton(enabled = !contentBusy, onClick = {
                    val next = contentCursor ?: return@TextButton
                    contentBusy = true
                    scope.launch {
                        try { loadContent(next) }
                        catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { contentError = "Could not load more media." }
                        finally { contentBusy = false }
                    }
                }) { Text("Load more") }
            }) else null,
            onOpen = { openPost = it })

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
    val context = LocalContext.current
    // Blocked accounts retain explicit unblock controls; other rows open the shared profile.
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
    Column(Modifier.fillMaxSize().padding(horizontal = MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        MobsterV3SocialHeader(when(kind) { "blocked" -> "Blocked accounts"; "followers" -> "Followers"; else -> "Following" },
            onBack, trailing = {
                IconButton(enabled = !busy, onClick = { run { load() } }) { Icon(Icons.Outlined.Refresh, "Refresh") }
            })
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
        if (loaded && !busy && error.isBlank() && rows.isEmpty()) Text("No accounts.")
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(rows, key = { it.getString("accountId") }) { row ->
                MobsterV3AccountRow(owner, row.optString("displayName"),
                    row.optString("username").takeIf { it.isNotBlank() }?.let { "@$it" }.orEmpty(),
                    avatarAsset = row.optString("avatarAssetId").takeIf { it.isNotBlank() && it != "null" },
                    onClick = if (kind == "blocked") null else ({ openMobsterPublicProfile(context, owner, row.getString("accountId")) }),
                    trailing = if (kind == "blocked") ({ TextButton(enabled = !busy, onClick = { selected = row }) { Text("Unblock") } }) else null)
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
