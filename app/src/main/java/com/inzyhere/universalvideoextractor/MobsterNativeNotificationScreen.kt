package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.clickable
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun MobsterNativeNotificationScreen(owner: String, launchId: String? = null, launchSequence: Int = 0, launchHandled:Int=-1, onLaunchHandled:(Int)->Unit={}, onBack: () -> Unit,launchModeration:Boolean=false,launchRightsClaim:Boolean=false) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val generation by MobsterSession.sessionGeneration.collectAsState()
    val stamp = remember(owner, generation) { MobsterSurfaceMemoryCache.Scope(owner, generation) }
    val cache = MobsterWarmSurfaceCache.memory
    val disk = remember(stamp) { MobsterNoticeRepository(context,owner,generation) }
    var diskEpoch by remember(stamp) { mutableLongStateOf(0L) }
    fun current() = MobsterSession.accountId.value == owner && MobsterSession.sessionGeneration.value == stamp.generation
    var selectedLive by remember(stamp) { mutableStateOf<MobsterNativeLiveApi.Room?>(null) }
    var followRequestsOpen by remember(stamp) { mutableStateOf(false) }
    var accountStatusOpen by remember(stamp) { mutableStateOf(false) }
    var rightsClaimOpen by remember(stamp) { mutableStateOf(false) }
    val revision = MobsterRealtimeRevision(owner,"notifications","relationships","content","comments")
    val latestRevision=rememberUpdatedState(revision)
    val initial = remember(stamp) { if (current()) cache.read(stamp, MobsterNotificationSnapshot.ROUTE, revision) else null }
    val restored = remember(stamp) { initial?.payload?.let(MobsterNotificationSnapshot::decode) }
    var items by remember(stamp) { mutableStateOf(restored?.rows.orEmpty()) }
    var cursor by remember(stamp) { mutableStateOf(restored?.cursor) }
    var busy by remember(stamp) { mutableStateOf(restored == null || initial?.fresh != true) }
    var error by remember(stamp) { mutableStateOf("") }
    var loaded by remember(stamp) { mutableStateOf(restored != null) }

    suspend fun invalidate() {
        if (!current()) return
        diskEpoch++
        cache.invalidate(stamp, MobsterNotificationSnapshot.ROUTE)
        try { disk.clear() } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { /* Live authorization remains mandatory. */ }
    }

    suspend fun load(next: String? = null) {
        if (!current()) return
        val ticket = cache.ticket(stamp)
        val requestRevision = latestRevision.value
        val observedEpoch=diskEpoch
        val path = "/me/notifications?limit=20" + (next?.let { "&cursor=" + Uri.encode(it) } ?: "")
        val result = MobsterSession.authenticated("GET", path, expectedId = owner)
        val rows = result.getJSONArray("items")
        if (!current() || observedEpoch!=diskEpoch) return
        val incoming = List(rows.length()) { rows.getJSONObject(it) }
        items = if (next == null) incoming else (items + incoming).distinctBy { it.getString("id") }
        cursor = result.optString("nextCursor").takeIf { !result.isNull("nextCursor") && it.isNotBlank() && it != next }
        loaded = true
        MobsterNotificationSnapshot.encode(items, cursor)?.let { payload ->
            if (current()) cache.put(ticket, MobsterNotificationSnapshot.ROUTE, requestRevision, payload, refresh = next == null)
        } ?: cache.invalidate(stamp, MobsterNotificationSnapshot.ROUTE)
        try { disk.save(items, next==null) { current() && observedEpoch==diskEpoch && latestRevision.value==requestRevision } }
        catch (cancelled: CancellationException) {
            kotlinx.coroutines.currentCoroutineContext().ensureActive()
            // A superseding local action invalidated the disk write, not the screen.
        } catch (_: Exception) { }
    }

    LaunchedEffect(stamp) {
        if (restored != null && initial?.fresh == true && initial.revision == revision) return@LaunchedEffect
        try {
            if (restored==null) {
                val observed=diskEpoch
                try {
                    val saved=disk.read()
                    if (saved!=null && current() && diskEpoch==observed && !loaded) {
                        items=saved; loaded=true
                    }
                } catch (cancelled: CancellationException) { throw cancelled }
                catch (_: Exception) { /* Continue with network. */ }
            }
            load(); error=""
        }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (failure: AccountError) {
            if (current() && failure.status in setOf(401,403,404)) { invalidate(); items=emptyList(); loaded=false }
            error="Could not load notifications."
        }
        catch (_: Exception) { error = "Could not load notifications." }
        finally { busy = false }
    }

    fun run(action: suspend () -> Unit) {
        if (busy || !current()) return
        busy = true
        error = ""
        scope.launch {
            try { action() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { error = "Could not update notifications. Refresh and try again." }
            finally { busy = false }
        }
    }

    key(stamp) { MobsterRealtimeRefresh(owner,revision,busy,initialApplied = revision) { run { load() } } }

    LaunchedEffect(stamp,launchId,launchSequence,launchModeration,launchRightsClaim) {
        if (launchId == null || launchHandled == launchSequence) return@LaunchedEffect
        onLaunchHandled(launchSequence)
        if(launchModeration||launchRightsClaim){
            // This opens only the currently authenticated account's status.
            // No social-notice lookup, implicit read or cross-account deep link.
            if(current()&&runCatching{java.util.UUID.fromString(launchId).toString()==launchId}.getOrDefault(false)){
                accountStatusOpen=launchModeration;rightsClaimOpen=launchRightsClaim
                selectedLive=null;followRequestsOpen=false
            }
            return@LaunchedEffect
        }
        accountStatusOpen=false;rightsClaimOpen=false
        try {
            val fresh = MobsterActivityNotice.get(owner,launchId)
            if (fresh != null && current()) {
                invalidate()
                MobsterSession.authenticated("POST","/me/notifications",
                    JSONObject().put("id",fresh.id).put("action","read"),expectedId=owner)
                fresh.open(context,owner) { selectedLive=it }
                load()
            } else error = "This activity is no longer available."
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { error = "Could not open this activity. Refresh and try again." }
    }

    fun update(id: String, action: String) = run {
        invalidate()
        MobsterSession.authenticated("POST", "/me/notifications",
            JSONObject().put("id", id).put("action", action), expectedId = owner)
        load()
    }

    if(rightsClaimOpen){
        androidx.activity.compose.BackHandler{rightsClaimOpen=false}
        MobsterRightsClaimsScreen(owner){rightsClaimOpen=false}
        return
    }
    if(accountStatusOpen) {
        androidx.activity.compose.BackHandler { accountStatusOpen=false }
        MobsterModerationNoticeScreen(owner) { accountStatusOpen=false }
        return
    }
    if(followRequestsOpen) {
        androidx.activity.compose.BackHandler { followRequestsOpen=false }
        MobsterFollowRequestsScreen(owner) { followRequestsOpen=false }
        return
    }
    selectedLive?.let { room ->
        androidx.activity.compose.BackHandler { selectedLive=null }
        MobsterImmersiveLiveViewer(owner,room,onClose={ selectedLive=null })
        return
    }
    Column(Modifier.fillMaxSize().padding(horizontal = MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        MobsterV3SocialHeader("Notifications", onBack, trailing = {
            IconButton(enabled = !busy, onClick = { run { load() } }) { Icon(Icons.Outlined.Refresh, "Refresh") }
        })
        ListItem(headlineContent={Text("Account status")},
            leadingContent={Icon(Icons.Outlined.Security,null)},
            trailingContent={Icon(Icons.Outlined.ChevronRight,null)},
            modifier=Modifier.clickable { accountStatusOpen=true })
        if(MobsterSocial.privateAccounts) ListItem(
            headlineContent={Text("Follow requests")},
            leadingContent={Icon(Icons.Outlined.PersonAdd,null)},
            trailingContent={Icon(Icons.Outlined.ChevronRight,null)},
            modifier=Modifier.clickable { followRequestsOpen=true })
        if (busy && !loaded) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) MobsterStateMessage("Notifications unavailable", error,
            actionLabel = "Retry", onAction = { if (!busy) run { load() } })
        if (loaded && !busy && error.isBlank() && items.isEmpty()) MobsterStateMessage("No new activity.", scene = MbScene.NOTIFICATIONS)
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(items, key = { it.getString("id") }) { entry ->
                val read = entry.optBoolean("read")
                var menu by remember(entry.getString("id")) { mutableStateOf(false) }
                val notice = MobsterActivityNotice.parse(entry) ?: return@items
                Row(Modifier.fillMaxWidth().padding(vertical=8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Box(Modifier.clickable { openMobsterPublicProfile(context,owner,notice.actorId) }) {
                        MobsterProfileAvatar(owner,notice.avatarId,size=48.dp)
                    }
                    Column(Modifier.weight(1f).clickable(enabled=!busy) {
                        run {
                            val fresh = MobsterActivityNotice.get(owner,notice.id)
                            if (fresh != null && current()) {
                                invalidate()
                                MobsterSession.authenticated("POST","/me/notifications",
                                    JSONObject().put("id",fresh.id).put("action","read"),expectedId=owner)
                                fresh.open(context,owner) { selectedLive=it }
                            } else error = "This activity is no longer available."
                            load()
                        }
                    }) {
                        Text(notice.title,style=MaterialTheme.typography.bodyLarge,
                            fontWeight=if(read) FontWeight.Normal else FontWeight.SemiBold)
                        Text(listOf(notice.handle,relativePostTime(entry.optString("createdAt")))
                            .filter { it.isNotBlank() }.joinToString(" · "),
                            style=MaterialTheme.typography.bodySmall,color=MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    if(!read) Surface(shape=androidx.compose.foundation.shape.CircleShape,
                        color=MaterialTheme.colorScheme.primary,modifier=Modifier.size(8.dp)) {}
                    Box {
                        IconButton(enabled = !busy, onClick = { menu = true }) { Icon(Icons.Outlined.MoreVert, "Notification options") }
                        DropdownMenu(menu, onDismissRequest = { menu = false }) {
                                    DropdownMenuItem(text = { Text(if (read) "Mark unread" else "Mark read") }, onClick = {
                                            menu = false; update(entry.getString("id"), if (read) "unread" else "read")
                                        })
                                        DropdownMenuItem(text = { Text("Dismiss") }, onClick = {
                                            menu = false; update(entry.getString("id"), "dismiss")
                                        })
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
