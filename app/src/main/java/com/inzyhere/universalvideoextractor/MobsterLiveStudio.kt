package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Videocam
import androidx.compose.ui.Alignment
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.runtime.key
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** Creator management only. An actual encoder and authorized media host are separate. */
@Composable
internal fun MobsterLiveStudio(owner: String, modifier: Modifier = Modifier) {
    val scope = rememberCoroutineScope()
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    var resumed by remember(lifecycle) { mutableStateOf(lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) }
    var operation by remember { mutableStateOf<Job?>(null) }
    var dashboard by remember { mutableStateOf<MobsterLiveStudioApi.Dashboard?>(null) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    var selected by remember { mutableStateOf<MobsterLiveStudioApi.Video?>(null) }
    var date by remember { mutableStateOf(LocalDateTime.now().plusMinutes(10).withSecond(0).withNano(0).toString()) }
    var minutes by remember { mutableStateOf("60") }
    var draft by remember { mutableStateOf<MobsterLiveStudioApi.Schedule?>(null) }
    var confirm by remember { mutableStateOf<Pair<String,String>?>(null) }
    var grant by remember { mutableStateOf<MobsterLiveStudioApi.PublishGrant?>(null) }
    var cameraRoom by remember(owner) { mutableStateOf<MobsterLiveStudioApi.Room?>(null) }
    var publishRoom by remember(owner) { mutableStateOf<MobsterLiveStudioApi.Room?>(null) }
    var liveTitle by remember(owner) { mutableStateOf("") }
    var followersOnly by remember(owner) { mutableStateOf(false) }
    var audienceReady by remember(owner) { mutableStateOf(!MobsterSocial.privateAccounts) }
    var privateAudience by remember(owner) { mutableStateOf(false) }
    var rightsConfirmed by remember(owner) { mutableStateOf(false) }
    var now by remember { mutableStateOf(Instant.now()) }
    val zone = remember { ZoneId.systemDefault() }
    val format = remember(zone) { DateTimeFormatter.ofPattern("dd MMM yyyy, HH:mm").withZone(zone) }
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, _ ->
            resumed = lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
            if (!resumed) {
                operation?.cancel()
                grant = null
                confirm = null
            }
        }
        lifecycle.addObserver(observer)
        onDispose { operation?.cancel(); lifecycle.removeObserver(observer); grant = null }
    }
    fun run(block: suspend () -> Unit) {
        if (busy || !resumed || MobsterSession.accountId.value != owner) return
        busy = true
        message = ""
        operation = scope.launch {
            try { block() }
            catch (e: CancellationException) { throw e }
            catch (e: AccountError) {
                message = when(e.status) {
                    401,403 -> "Sign in again to manage rooms."
                    404 -> "Room or eligible video unavailable."
                    409 -> "Room state changed or limit reached. Refresh."
                    429 -> "Request limit reached. Try later."
                    503 -> "Live studio is not enabled."
                    else -> "Request failed. Refresh before retrying."
                }
            } catch (_: Exception) { message = "Request not confirmed. Refresh before retrying." }
            finally { busy = false }
        }
    }
    suspend fun reload() {
        dashboard = MobsterLiveStudioApi.dashboard(owner)
        if(MobsterSocial.privateAccounts) {
            audienceReady=false
            privateAudience=MobsterSession.authenticated("GET","/me/privacy",expectedId=owner)
                .getString("accountMode")=="private"
            if(privateAudience) followersOnly=true
            audienceReady=true
        } else { privateAudience=false; audienceReady=true }
    }
    LaunchedEffect(resumed) {
        if (resumed) {
            if (!busy) run { reload() }
            while (true) {
                now = Instant.now()
                if (grant?.expiry?.isAfter(now) == false) grant = null
                delay(1_000L)
            }
        }
    }
    val publishTarget = publishRoom
    if (publishTarget != null) {
        key(owner,publishTarget.id) {
            MobsterCameraPublisher(owner,publishTarget,modifier,onBack={publishRoom=null;run { reload() }})
        }
        return
    }
    val cameraTarget = cameraRoom
    if (cameraTarget != null) {
        key(owner,cameraTarget.id) {
            MobsterLiveCameraPreview(owner,cameraTarget,modifier,onBack={cameraRoom=null})
        }
        return
    }
    val activeOwner by MobsterSession.accountId.collectAsState()
    val canAct = resumed && !busy && activeOwner == owner
    val current = dashboard
    val previewFrame = if (activeOwner == owner) selected?.let { nativePoster(MobsterCommunityMedia.reference(it.id, true)) } else null
    Column(modifier.fillMaxWidth()) {
        LazyColumn(Modifier.weight(1f).fillMaxWidth(),
            contentPadding = PaddingValues(horizontal = MobsterSpacing.md, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item {
                Text("Go live",style=MaterialTheme.typography.headlineSmall)
                Text("Broadcast from your camera. No video archive or replay is created.",
                    style=MaterialTheme.typography.bodyMedium)
                if (current?.cameraCreationAvailable == true && MobsterCameraPublisherAvailable) {
                    OutlinedTextField(value=liveTitle,onValueChange={liveTitle=it.take(300)},
                        enabled=canAct,label={Text("Live title")},singleLine=true,modifier=Modifier.fillMaxWidth())
                    Row(verticalAlignment=Alignment.CenterVertically) {
                        Checkbox(checked=rightsConfirmed,onCheckedChange={rightsConfirmed=it},enabled=canAct)
                        Text("I am authorized to broadcast the video and audio.")
                    }
                    Row(verticalAlignment=Alignment.CenterVertically) {
                        Checkbox(checked=followersOnly,onCheckedChange={followersOnly=it},
                            enabled=canAct && audienceReady && !privateAudience)
                        Text(if(followersOnly) "Followers only" else "All signed-in users")
                    }
                    Button(enabled=canAct && audienceReady && liveTitle.isNotBlank() && rightsConfirmed,
                        onClick={run {
                            publishRoom=MobsterLiveStudioApi.createCameraRoom(owner,liveTitle,if(followersOnly) "followers" else "signed_in")
                        }},modifier=Modifier.fillMaxWidth()) { Text("Continue to camera") }
                } else if (current != null) {
                    Text("Camera broadcasting is not available for this account or installation.",
                        color=MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Box(Modifier.fillMaxWidth().aspectRatio(16f / 9f).clip(RoundedCornerShape(12.dp))
                    .background(MaterialTheme.colorScheme.surfaceVariant),
                    contentAlignment = Alignment.Center) {
                    if (previewFrame != null) {
                        Image(previewFrame.asImageBitmap(), "Selected published video preview",
                            Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                    } else {
                        Column(horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Icon(Icons.Outlined.Videocam, null, Modifier.size(44.dp))
                            Text(if (selected == null) "Choose published video" else "Preview unavailable",
                                style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                    Surface(Modifier.align(Alignment.TopStart).padding(10.dp),
                        color = MaterialTheme.colorScheme.background.copy(alpha = .92f),
                        shape = RoundedCornerShape(6.dp)) {
                        Text("Preview · not broadcasting", modifier = Modifier.padding(8.dp),
                            style = MaterialTheme.typography.labelSmall)
                    }
                }
                CreationCreatorIdentity(owner)
                HorizontalDivider(color = MaterialTheme.colorScheme.outline.copy(alpha = .35f))
                selected?.let {
                    Text("Selected video", style = MaterialTheme.typography.labelMedium)
                    Text(it.title.ifBlank { "Untitled video" }, style = MaterialTheme.typography.titleMedium)
                }
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween) {
                    Text("Schedule", style = MaterialTheme.typography.titleMedium)
                    IconButton(enabled = canAct, onClick = { run { reload() } }) {
                        Icon(Icons.Outlined.Refresh, "Refresh studio")
                    }
                }
                if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (message.isNotBlank()) Text(message, style = MaterialTheme.typography.bodySmall)
                if (current?.truncated == true) Text("Showing up to 100 recent rooms and eligible videos.",
                    style = MaterialTheme.typography.bodySmall)
                Text("Schedule a room before authorizing a camera or encoder.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (current != null) {
            item {
                Text("Stream setup",style=MaterialTheme.typography.titleMedium)
                if (current.videos.isEmpty()) Text("No eligible published videos.")
                if (draft != null) Text("A schedule request is pending confirmation. Retry the same request or refresh.",style=MaterialTheme.typography.bodySmall)
            }
            items(current.videos,key={"video-"+it.id}) { video ->
                Row {
                    RadioButton(selected=selected?.id==video.id,enabled=canAct && draft==null,
                        onClick={selected=video})
                    Text(video.title.ifBlank { "Untitled video" },modifier=Modifier.padding(top=12.dp))
                }
            }
            item {
                OutlinedTextField(value=date,onValueChange={date=it.take(16)},enabled=canAct && draft==null,
                    label={Text("Local start (YYYY-MM-DDTHH:mm)")},singleLine=true,modifier=Modifier.fillMaxWidth())
                OutlinedTextField(value=minutes,onValueChange={minutes=it.filter(Char::isDigit).take(4)},enabled=canAct && draft==null,
                    label={Text("Duration in minutes")},singleLine=true,modifier=Modifier.fillMaxWidth())
                if(draft!=null) TextButton(enabled=canAct,onClick={
                    run {
                        reload()
                        // No silent retry with a fresh UUID. Explicit discard only after refresh.
                        draft=null
                        selected=null
                        message="Request cleared. Check your rooms before scheduling again."
                    }
                }) { Text("Refresh and clear request") }
                }
                item {
                    HorizontalDivider(color = MaterialTheme.colorScheme.outline.copy(alpha = .35f))
                    Text("Your broadcasts", style = MaterialTheme.typography.titleMedium)
                }
            items(current.rooms,key={"room-"+it.id}) { room ->
                Column(Modifier.fillMaxWidth().padding(vertical=4.dp)) {
                    Text(room.title.ifBlank { "Live room" },style=MaterialTheme.typography.titleMedium)
                    val expired = !now.isBefore(room.end)
                    val fresh = room.heartbeat?.let { !it.isAfter(now) && it.isAfter(now.minusSeconds(90)) } == true
                    Text(when {
                        expired && room.state in setOf("scheduled","broadcasting") -> "Schedule ended"
                        room.state == "broadcasting" && !fresh -> "Broadcast status stale"
                        room.state == "broadcasting" -> "Broadcasting at last check"
                        else -> room.state.replaceFirstChar { it.uppercase() }
                    },style=MaterialTheme.typography.labelMedium)
                    Text(format.format(room.start)+" – "+format.format(room.end),style=MaterialTheme.typography.bodySmall)
                    if (room.state in setOf("scheduled","broadcasting")) {
                        Row(horizontalArrangement=Arrangement.spacedBy(4.dp)) {
                            TextButton(enabled=canAct,onClick={
                                confirm=room.id to if (room.state=="scheduled") "cancel" else "end"
                            }) { Text(if(room.state=="scheduled") "Cancel" else "End") }
                            if (!room.ephemeral && !expired && !now.isBefore(room.start.minusSeconds(120))) {
                                TextButton(enabled=canAct,onClick={
                                    grant=null
                                    confirm=room.id to "issue"
                                }) { Text("Stream key") }
                            }
                            TextButton(enabled=canAct,onClick={ confirm=room.id to "revoke" }) { Text("Revoke key") }
                        }
                    }
                    if (!expired && room.state in setOf("scheduled","broadcasting")) {
                        if (!room.ephemeral) TextButton(enabled=canAct,onClick={cameraRoom=room}) {Text("Camera preview")}
                        if (MobsterCameraPublisherAvailable && !now.isBefore(room.start.minusSeconds(120))) {
                            TextButton(enabled=canAct,onClick={publishRoom=room}) {Text(if(room.ephemeral) "Open camera" else "Camera broadcast (test)")}
                        }
                    }
                    HorizontalDivider()
                }
            }

            }
        }
        if (current != null) {
            Surface(color = MaterialTheme.colorScheme.background, tonalElevation = 0.dp) {
                Column(Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md, vertical = 8.dp)) {
                Button(enabled=canAct && (selected!=null || draft!=null),
                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp),
                    shape = RoundedCornerShape(24.dp), onClick={
                    val existing=draft
                    val request=existing ?: try {
                        val video=selected ?: return@Button
                        val times=MobsterLiveStudioApi.scheduleTime(date,minutes.toInt(),zone,Instant.now())
                        MobsterLiveStudioApi.Schedule(UUID.randomUUID().toString(),video.id,times.first,times.second)
                    } catch (_: Exception) {
                        message="Enter a valid local start within seven days and duration 1–1440 minutes."
                        return@Button
                    }
                    draft=request
                    run {
                        MobsterLiveStudioApi.schedule(owner,request)
                        draft=null
                        selected=null
                        reload()
                        message="Room scheduled."
                    }
                }) { Text(if(draft==null) "Schedule" else "Retry schedule") }

                }
            }
        }
    }

    confirm?.let { (room,action) ->
        AlertDialog(onDismissRequest={confirm=null},
            title={Text(when(action){"issue"->"Rotate stream credential?";"revoke"->"Revoke stream credential?";"end"->"End broadcast?";else->"Cancel broadcast?"})},
            text={Text(if(action=="issue") "This replaces the previous credential and may disconnect an active encoder."
                else "This changes the room or its stream authorization.")},
            confirmButton={TextButton(enabled=canAct,onClick={
                confirm=null
                grant=null
                run {
                    when(action) {
                        "issue" -> grant=MobsterLiveStudioApi.issue(owner,room)
                        "revoke" -> { MobsterLiveStudioApi.revoke(owner,room); message="Stream credential revoked." }
                        else -> { MobsterLiveStudioApi.action(owner,room,action); reload() }
                    }
                }
            }) {Text("Confirm")}},
            dismissButton={TextButton(onClick={confirm=null}){Text("Back")}})
    }
    grant?.let { key ->
        // Do not persist or copy the credential automatically. Secure dialog
        // prevents standard screenshots; the user can manually enter it in an encoder.
        androidx.compose.ui.window.Dialog(onDismissRequest={grant=null},
            properties=androidx.compose.ui.window.DialogProperties(
                securePolicy=androidx.compose.ui.window.SecureFlagPolicy.SecureOn)) {
            Surface(shape=MaterialTheme.shapes.large) {
                Column(Modifier.padding(20.dp),verticalArrangement=Arrangement.spacedBy(8.dp)) {
                    Text("Private encoder credential",style=MaterialTheme.typography.titleLarge)
                    Text("Username: publisher")
                    Text(key.token,style=MaterialTheme.typography.bodyMedium)
                    Text("Expires "+format.format(key.expiry),style=MaterialTheme.typography.bodySmall)
                    Text("Use only with your authorized media host. This does not start a stream.",style=MaterialTheme.typography.bodySmall)
                    TextButton(onClick={grant=null}) {Text("Hide")}
                }
            }
        }
    }
}
