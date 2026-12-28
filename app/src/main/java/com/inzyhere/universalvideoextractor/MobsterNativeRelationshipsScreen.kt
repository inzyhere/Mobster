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
import androidx.paging.LoadState
import androidx.paging.compose.collectAsLazyPagingItems
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun MobsterNativePublicProfile(owner: String, target: String, onBack: () -> Unit) {
    val context=LocalContext.current
    val generation by MobsterSession.sessionGeneration.collectAsState()
    val sessionStamp=generation
    fun current()=MobsterSession.accountId.value==owner && MobsterSession.sessionGeneration.value==sessionStamp
    var list by rememberSaveable(owner, target,generation) { mutableStateOf<String?>(null) }
    var contentTab by rememberSaveable(owner,target,generation) { mutableStateOf("posts") }
    var openPost by remember(owner,target,generation) { mutableStateOf<NativePost?>(null) }
    val gridState = rememberLazyGridState()
    val scope = rememberCoroutineScope()
    var profile by remember(owner,target,generation) { mutableStateOf<JSONObject?>(null) }
    var busy by remember(owner,target,generation) { mutableStateOf(true) }
    var error by remember(owner,target,generation) { mutableStateOf("") }
    var confirm by remember(owner,target,generation) { mutableStateOf(false) }
    var headerVerified by remember(owner,target,generation) { mutableStateOf(false) }
    var denied by remember(owner,target,generation) { mutableStateOf(false) }

    val remoteRevision=MobsterRealtimeRevision(owner,"relationships","profile","content")
    val latestRevision=rememberUpdatedState(remoteRevision)
    var remoteReload by remember(owner,target,generation) { mutableIntStateOf(0) }
    val repository=remember(owner,target,contentTab,generation) {
        MobsterPublicProfileRepository(context,owner,target,contentTab,generation,
            revision={latestRevision.value},active={current() && !denied})
    }
    val flow=repository.posts
    val content=if(!denied) flow.collectAsLazyPagingItems() else null
    var appliedReload by remember(repository) { mutableIntStateOf(remoteReload) }
    LaunchedEffect(repository,remoteReload) {
        if(appliedReload!=remoteReload && !denied && current()) { appliedReload=remoteReload; content?.refresh() }
    }
    MobsterRealtimeRefresh(owner,remoteRevision,busy) { remoteReload++ }
    LaunchedEffect(owner,target,generation,remoteReload) {
        if(!current()) return@LaunchedEffect
        busy=true; headerVerified=false
        try {
            if(profile==null && !denied && remoteReload==0) {
                try { repository.readHeader()?.takeIf { current() }?.let { profile=it } }
                catch(c:CancellationException) { throw c } catch(_:Exception) {}
            }
            val result=MobsterSession.authenticated("GET","/community/profiles/"+Uri.encode(target),
                expectedId=owner,requestGuard={current()})
            if(current()) {
                check(result.optString("accountId")==target)
                denied=false; profile=result; headerVerified=true; error=""
                try { repository.saveHeader(result) } catch(c:CancellationException) { throw c } catch(_:Exception) {}
            }
        } catch(c:CancellationException) { throw c }
        catch(e:AccountError) {
            if(current() && e.status in setOf(400,401,403,404)) {
                try { repository.clearTarget() } catch(c:CancellationException) { throw c } catch(_:Exception) {}
                denied=true; profile=null
            }
            error="Profile unavailable."
        } catch(_:Exception) { error="Profile unavailable." }
        finally { if(current())busy=false }
    }
    // Collect follow acknowledgements even while a profile child is visible.
    LaunchedEffect(owner,target,generation) {
        MobsterSocialOutbox.acknowledgements.collect { ack ->
            if(current() && ack.owner==owner && ack.generation==MobsterSession.sessionGeneration.value &&
                ack.route=="/me/follow" && ack.target==target) {
                profile?.let { value ->
                    profile=JSONObject(value.toString()).put("following",ack.result.getBoolean("following"))
                    try { profile?.let { repository.saveHeader(it) } }
                    catch(c:CancellationException) { throw c } catch(_:Exception) {}
                }
            }
        }
    }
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

    val contentBusy=content?.loadState?.refresh is LoadState.Loading
    val contentError=content?.loadState?.refresh is LoadState.Error
    fun run(action: suspend () -> Unit) {
        if (busy || !current()) return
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
        var menu by remember(owner,target,generation) { mutableStateOf(false) }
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
        if ((busy && profile==null) || (contentBusy && (content?.itemCount ?: 0)==0)) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
        if (contentError) TextButton(onClick = { remoteReload++ }) { Text("Could not load creator media. Retry") }
        MobsterProfileMediaGrid(owner, gridState, emptyList(), modifier = Modifier.weight(1f),
            pagedPosts=content,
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
                            FilledTonalButton(enabled = !busy && headerVerified, onClick = {
                                run {
                                    val submission=MobsterSocialOutbox.submit(owner,"/me/follow",
                                        JSONObject().put("targetId",target).put("following",!following),guard={ current() })
                                    if(submission is MobsterSocialOutbox.Submission.Queued) {
                                        error="Follow change queued."
                                        return@run
                                    }
                                    val result=(submission as MobsterSocialOutbox.Submission.Committed).response
                                    if (current()) {
                                        profile = JSONObject(value.toString()).put("following",result.getBoolean("following"))
                                        profile?.let { repository.saveHeader(it) }
                                    }
                                }
                            }) { Text(if (following) "Unfollow" else "Follow") }
                        }
                    }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
                        MobsterUnderlineTab("Posts", contentTab == "posts") { contentTab = "posts" }
                        MobsterUnderlineTab("Creator media", contentTab == "assets") { contentTab = "assets" }
                    }
                }
                if (!contentBusy && !contentError && !denied && (content?.itemCount ?: 0)==0) Text("No published media.",
                    style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            },
            footer = if(content?.loadState?.append is LoadState.Error) ({
                TextButton(onClick={content?.retry()}) { Text("Retry loading media") }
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
                if (current()) { repository.clearTarget(); denied=true; onBack() }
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
