package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.ui.Alignment
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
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
    var openPost by remember(owner,target,generation) { mutableStateOf<NativePost?>(null) }
    val scope = rememberCoroutineScope()
    var profile by remember(owner,target,generation) { mutableStateOf<JSONObject?>(null) }
    var busy by remember(owner,target,generation) { mutableStateOf(true) }
    var error by remember(owner,target,generation) { mutableStateOf("") }
    var confirm by remember(owner,target,generation) { mutableStateOf(false) }
    var headerVerified by remember(owner,target,generation) { mutableStateOf(false) }
    var denied by remember(owner,target,generation) { mutableStateOf(false) }

    val remoteRevision=MobsterRealtimeRevision(owner,"relationships","profile","content")
    val latestRevision=rememberUpdatedState(remoteRevision)
    var verifiedRevision by remember(owner,target,generation) { mutableLongStateOf(-1L) }
    val privacyRequired=MobsterSocial.privateAccounts || profile?.has("canViewContent")==true ||
        profile?.optBoolean("private")==true
    val allowedProjection=profile?.let { if(it.has("canViewContent"))
        it.optBoolean("canViewContent") else !it.optBoolean("private") } ?: false
    val contentAuthorized=current() && !denied &&
        (!privacyRequired || (headerVerified && verifiedRevision==remoteRevision && allowedProjection))
    var remoteReload by remember(owner,target,generation) { mutableIntStateOf(0) }
    var explicitRefresh by remember(owner,target,generation) { mutableIntStateOf(0) }
    val refreshTick=MobsterVisibleSocialRefresh(owner,list==null && openPost==null, busy)
    // One header repository; media tabs have independent persistent pagers.
    val repository=remember(owner,target,generation) {
        MobsterPublicProfileRepository(context,owner,target,"posts",generation,
            revision={latestRevision.value},active={current() && !denied})
    }
    val media=rememberMobsterProfileContent(owner,target,generation,remoteRevision,
        refreshKey=explicitRefresh,active=contentAuthorized)
    val content=media.rows
    MobsterRealtimeRefresh(owner,remoteRevision,busy,initialApplied=remoteRevision) { remoteReload++ }
    LaunchedEffect(owner,target,generation,remoteReload,refreshTick,list,remoteRevision) {
        if(list!=null && (!privacyRequired || verifiedRevision==remoteRevision)) return@LaunchedEffect
        val requestReload=remoteReload
        val requestRevision=remoteRevision
        if(!current()) return@LaunchedEffect
        busy=true
        try {
            if(profile==null && !denied && remoteReload==0) {
                try { repository.readHeader()?.takeIf { current() }?.let { profile=it } }
                catch(c:CancellationException) { throw c } catch(_:Exception) {}
            }
            val result=MobsterSession.authenticated("GET","/community/profiles/"+Uri.encode(target),
                expectedId=owner,requestGuard={current()})
            if(current() && requestReload==remoteReload && requestRevision==latestRevision.value) {
                check(result.optString("accountId")==target)
                denied=false; profile=result; headerVerified=true; verifiedRevision=requestRevision; error=""
                val accessible=if(result.has("canViewContent")) result.optBoolean("canViewContent") else !result.optBoolean("private")
                if(!accessible) {
                    openPost=null; list=null
                    try { repository.clearTarget() } catch(c:CancellationException) { throw c } catch(_:Exception) {}
                }
                try { repository.saveHeader(result) } catch(c:CancellationException) { throw c } catch(_:Exception) {}
            }
        } catch(c:CancellationException) { throw c }
        catch(e:AccountError) {
            if(current() && requestReload==remoteReload && e.status in setOf(400,401,403,404)) {
                try { repository.clearTarget() } catch(c:CancellationException) { throw c } catch(_:Exception) {}
                denied=true; profile=null; headerVerified=false; openPost=null; list=null
            }
            if(current() && requestReload==remoteReload) error="Profile unavailable."
        } catch(_:Exception) { if(current() && requestReload==remoteReload) error="Profile unavailable." }
        finally { if(current() && requestReload==remoteReload)busy=false }
    }
    // Collect follow acknowledgements even while a profile child is visible.
    LaunchedEffect(owner,target,generation) {
        MobsterSocialOutbox.acknowledgements.collect { ack ->
            if(current() && ack.owner==owner && ack.generation==MobsterSession.sessionGeneration.value &&
                ack.route=="/me/follow" && ack.target==target) {
                // An idempotency replay can carry a historically correct count
                // after a newer write. Do not replace the current header with it.
                // The direct foreground receipt is rendered immediately below.
                remoteReload++
            }
        }
    }
    LaunchedEffect(contentAuthorized) {
        if(!contentAuthorized && privacyRequired) { openPost=null; list=null }
    }
    openPost?.takeIf { contentAuthorized }?.let { post ->
        BackHandler { openPost = null }
        Column(Modifier.fillMaxSize().padding(horizontal = 12.dp)) {
            MobsterV3SocialHeader("", onBack = { openPost = null }, close = true)
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState())) {
                NativePostCard(owner, post) { openPost = null }
            }
        }
        return
    }
    list?.takeIf { contentAuthorized }?.let { kind ->
        BackHandler { list = null }
        key(kind) {
            if (kind == "posts") MobsterNativeCommunityScreen(owner, onBack = { list = null }, creatorId = target)
            else if (kind == "assets") MobsterNativeCreatorAssets(owner, target, onBack = { list = null })
            else MobsterNativeRelationshipsScreen(owner, target, kind, onBack = { list = null })
        }
        return
    }

    val contentBusy=contentAuthorized && content?.loadState?.refresh is LoadState.Loading
    val contentError=contentAuthorized && content?.loadState?.refresh is LoadState.Error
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
                        DropdownMenuItem(text = { Text("Refresh") }, onClick = { menu = false; explicitRefresh++; remoteReload++ })
                        if (owner != target) DropdownMenuItem(text = { Text("Block account") }, onClick = { menu = false; confirm = true })
                    }
                }
            })
        if ((busy && profile==null) || (contentBusy && (content?.itemCount ?: 0)==0)) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
        if (contentError) TextButton(onClick = { explicitRefresh++; remoteReload++ }) { Text("Could not load creator media. Retry") }
        MobsterProfileMediaGrid(owner, media.grid, emptyList(), modifier = Modifier.weight(1f),
            pagedPosts=content.takeIf { contentAuthorized },
            header = {
                profile?.let { value ->
                    val avatar = value.optString("avatarAssetId").takeIf { it != "null" && it.isNotBlank() }
                    MobsterProfileIdentity(owner, value, value.optString("displayName"), handle, avatar,
                        onStat = { field -> if(contentAuthorized) when(field) {
                            "followerCount" -> list = "followers"
                            "followingCount" -> list = "following"
                            else -> media.select(MobsterProfileTab.Posts)
                        } }) {
                        if (owner != target) {
                            val following = value.optBoolean("following")
                            val requested=value.optString("relationshipState")=="requested"
                            FilledTonalButton(enabled = !busy && headerVerified, onClick = {
                                run {
                                    val submission=MobsterSocialOutbox.submit(owner,"/me/follow",
                                        JSONObject().put("targetId",target).put("following",!following && !requested),guard={ current() })
                                    if(submission is MobsterSocialOutbox.Submission.Queued) {
                                        error="Follow change queued."
                                        return@run
                                    }
                                    val result=(submission as MobsterSocialOutbox.Submission.Committed).response
                                    if (current()) {
                                        profile = profile?.let { mobsterMergeFollowReceipt(it,result) }
                                        remoteReload++
                                        profile?.let { repository.saveHeader(it) }
                                    }
                                }
                            }) { Text(if (following) "Following" else if(requested) "Requested" else "Follow") }
                        }
                    }
                    if(owner!=target) Row(verticalAlignment=Alignment.CenterVertically) {
                        if(MobsterSocial.messages) TextButton(onClick={MobsterSocial.chat(target)}) { Text("Message") }
                        if(contentAuthorized && headerVerified && MobsterSocial.stories && value.optBoolean("activeStory"))
                            TextButton(onClick={MobsterSocial.viewerSegment=null;MobsterSocial.viewer=target}) { Text("View Story") }
                    }
                    if(contentAuthorized) MobsterProfileTabs(media)
                    else if(headerVerified && verifiedRevision==remoteRevision && !allowedProjection) {
                        Column(Modifier.fillMaxWidth().padding(vertical=32.dp),
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            MbIllustration(MbScene.PRIVATE_PROFILE, modifier = Modifier.width(180.dp))
                            Text("This account is private", style=MaterialTheme.typography.titleMedium)
                            Text("Follow this account to see its posts and media.",
                                style=MaterialTheme.typography.bodyMedium, color=MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
                if (contentAuthorized && !contentBusy && !contentError && !denied && (content?.itemCount ?: 0)==0) Text("No published "+media.tab.label.lowercase()+".",
                    style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            },
            footer = if(contentAuthorized && content?.loadState?.append is LoadState.Error) ({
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
    val generation by MobsterSession.sessionGeneration.collectAsState()
    val listStamp=generation
    fun currentList()=MobsterSession.accountId.value==owner && MobsterSession.sessionGeneration.value==listStamp
    val scope = rememberCoroutineScope()
    var rows by remember(owner,target,kind,generation) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var cursor by remember(owner,target,kind,generation) { mutableStateOf<String?>(null) }
    var busy by remember(owner,target,kind,generation) { mutableStateOf(true) }
    var loaded by remember(owner,target,kind,generation) { mutableStateOf(false) }
    var error by remember(owner,target,kind,generation) { mutableStateOf("") }
    var selected by remember(owner,target,kind,generation) { mutableStateOf<JSONObject?>(null) }
    suspend fun load(next: String? = null) {
        val route = if (kind == "blocked") "/me/blocked" else "/community/profiles/" + Uri.encode(target) + "/" + kind
        val result = MobsterSession.authenticated("GET", route + "?limit=30" +
            (next?.let { "&cursor=" + Uri.encode(it) } ?: ""), expectedId = owner,requestGuard={currentList()})
        if (!currentList()) return
        val array = result.getJSONArray("items")
        val page = List(array.length()) { array.getJSONObject(it) }
        rows = if (next == null) page else (rows + page).distinctBy { it.getString("accountId") }
        cursor = if (result.isNull("nextCursor")) null else result.getString("nextCursor")
        loaded = true
    }
    val remoteRevision=MobsterRealtimeRevision(owner,"relationships")
    var remoteReload by remember(owner,target) { mutableIntStateOf(0) }
    MobsterRealtimeRefresh(owner,remoteRevision,busy,initialApplied=remoteRevision) { remoteReload++ }
    val refreshTick = MobsterVisibleSocialRefresh(owner,selected==null,busy)
    LaunchedEffect(owner,target,kind,generation,remoteReload,refreshTick) {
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

/** A receipt can arrive both directly and through the outbox. Counts are absolute
 * snapshots, not deltas; never double-increment on duplicate delivery. */
internal fun mobsterMergeFollowReceipt(profile:JSONObject,result:JSONObject):JSONObject =
    JSONObject(profile.toString()).apply {
        put("following",result.getBoolean("following"))
        if (result.opt("receiptReplayed") == true) remove("followerCount")
        else result.optLong("followerCount",-1).takeIf { it>=0 }?.let { put("followerCount",it) }
        if(result.optString("relationshipState")=="requested") {
            put("relationshipState","requested")
            if(!result.has("followerCount")) remove("followerCount")
        } else remove("relationshipState")
        remove("_etag")
    }
