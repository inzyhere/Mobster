package com.inzyhere.universalvideoextractor

import android.net.Uri
import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.clickable
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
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

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterNativeNotificationScreen(owner: String, launchId: String? = null, launchSequence: Int = 0, launchHandled:Int=-1, onLaunchHandled:(Int)->Unit={}, onBack: () -> Unit) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var selectedLive by remember(owner) { mutableStateOf<MobsterNativeLiveApi.Room?>(null) }
    var selectedExternal by remember(owner) { mutableStateOf<Pair<String, String?>?>(null) }
    val revision = MobsterRealtimeRevision(owner,"notifications","relationships","content","comments")
    var items by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var cursor by remember(owner) { mutableStateOf<String?>(null) }
    var busy by remember(owner) { mutableStateOf(true) }
    var error by remember(owner) { mutableStateOf("") }
    var loaded by remember(owner) { mutableStateOf(false) }
    val registrationRevision by MobsterNativePush.registrationChanges.collectAsState()
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val resumed = lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    var registrationRetry by remember(owner) { mutableIntStateOf(0) }
    var pushStatus by remember(owner) { mutableStateOf<JSONObject?>(null) }
    var statusChecked by remember(owner) { mutableStateOf(false) }
    val permissionGranted = MobsterNativePush.permitted(context)
    val permissionLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        registrationRetry++
        MobsterNativePush.schedule(followUp = true)
    }
    LaunchedEffect(owner, registrationRevision, registrationRetry, resumed) {
        if (!resumed) return@LaunchedEffect
        statusChecked = false
        try {
            val result = MobsterSession.authenticated("GET","/me/notifications/devices",expectedId=owner)
            if (MobsterSession.accountId.value == owner) pushStatus = result
        } catch (cancelled:CancellationException) { throw cancelled }
        catch (_:Exception) { pushStatus = null }
        finally { statusChecked = true }
    }
    val pushReady = permissionGranted && pushStatus?.optBoolean("registered") == true &&
        pushStatus?.optBoolean("deliveryEnabled") == true && MobsterNativePush.binding(owner) != null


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

    LaunchedEffect(owner,launchId,launchSequence) {
        if (launchId == null || launchHandled == launchSequence) return@LaunchedEffect
        onLaunchHandled(launchSequence)
        try {
            val fresh = MobsterActivityNotice.get(owner,launchId)
            if (fresh != null && MobsterSession.accountId.value == owner) {
                MobsterSession.authenticated("POST","/me/notifications",
                    JSONObject().put("id",fresh.id).put("action","read"),expectedId=owner)
                fresh.open(context,owner, onExternalDiscussion = { post, comment -> selectedExternal = post to comment }) { selectedLive=it }
                load()
            } else error = "This activity is no longer available."
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { error = "Could not open this activity. Refresh and try again." }
    }

    fun update(id: String, action: String) = run {
        MobsterSession.authenticated("POST", "/me/notifications",
            JSONObject().put("id", id).put("action", action), expectedId = owner)
        load()
    }

    selectedLive?.let { room ->
        androidx.activity.compose.BackHandler { selectedLive=null }
        MobsterImmersiveLiveViewer(owner,room,onClose={ selectedLive=null })
        return
    }
    selectedExternal?.let { (post, comment) ->
        ModalBottomSheet(onDismissRequest = { selectedExternal = null },
            sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
            MobsterNativeCommentScreen(owner, post, focusCommentId = comment) { selectedExternal = null }
        }
    }
    Column(Modifier.fillMaxSize().padding(horizontal = MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        MobsterV3SocialHeader("Notifications", onBack, trailing = {
            IconButton(enabled = !busy, onClick = { run { load() } }) { Icon(Icons.Outlined.Refresh, "Refresh") }
        })
        if (!pushReady) {
            val serviceDisabled = pushStatus?.let { !it.optBoolean("registrationEnabled") || !it.optBoolean("deliveryEnabled") } == true
            Row(Modifier.fillMaxWidth().padding(vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Icon(Icons.Outlined.Notifications, contentDescription = null)
                Text(when {
                    !permissionGranted -> "System notifications are off"
                    serviceDisabled -> "Push delivery is unavailable"
                    !statusChecked -> "Checking system notifications"
                    else -> "This device is not confirmed for push"
                }, Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                TextButton(onClick = {
                    if (!permissionGranted) {
                        if (MobsterPermissionPolicy.notificationRequiresRuntimePrompt(context)) {
                            MobsterPermissionPolicy.recordNotificationPrompt(context)
                            permissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                        } else runCatching { context.startActivity(MobsterPermissionPolicy.notificationSettings(context)) }
                    } else {
                        registrationRetry++
                        MobsterNativePush.schedule(followUp = true)
                    }
                }) { Text(if (!permissionGranted) "Enable" else "Retry") }
            }
        }
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) MobsterStateMessage("Notifications unavailable", error,
            actionLabel = "Retry", onAction = { if (!busy) run { load() } })
        if (loaded && !busy && error.isBlank() && items.isEmpty()) MobsterStateMessage("No new activity.")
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
                            if (fresh != null && MobsterSession.accountId.value == owner) {
                                MobsterSession.authenticated("POST","/me/notifications",
                                    JSONObject().put("id",fresh.id).put("action","read"),expectedId=owner)
                                fresh.open(context,owner, onExternalDiscussion = { post, comment -> selectedExternal = post to comment }) { selectedLive=it }
                            } else error = "This activity is no longer available."
                            load()
                        }
                    }) {
                        Text(notice.title,style=MaterialTheme.typography.bodyLarge,
                            fontWeight=if(read) FontWeight.Normal else FontWeight.SemiBold)
                        if (notice.contextLine.isNotBlank()) Text(notice.contextLine,
                            style = MaterialTheme.typography.bodySmall, maxLines = 2,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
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
