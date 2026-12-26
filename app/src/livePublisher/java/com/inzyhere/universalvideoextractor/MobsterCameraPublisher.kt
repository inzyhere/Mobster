package com.inzyhere.universalvideoextractor

import android.Manifest
import android.content.pm.PackageManager
import android.os.SystemClock
import android.view.SurfaceHolder
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.pedro.common.AudioCodec
import com.pedro.common.ConnectChecker
import com.pedro.common.VideoCodec
import com.pedro.common.socket.base.SocketType
import com.pedro.library.rtmp.RtmpCamera2
import com.pedro.library.view.OpenGlView
import java.net.URI
import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive

internal const val MobsterCameraPublisherAvailable = true

private fun endpoint(room:String,grant:MobsterLiveStudioApi.PublishGrant):String {
    val root=URI(BuildConfig.MOBSTER_LIVE_RTMPS_ORIGIN)
    require(root.scheme=="rtmps" && root.host!=null && root.port in 1..65535 &&
        root.rawUserInfo==null && root.rawQuery==null && root.rawFragment==null && root.rawPath.isEmpty())
    require(UUID.fromString(room).toString()==room && grant.roomId==room)
    require(MobsterNativeLiveApi.opaque(grant.token,43,43))
    // MediaMTX query authentication; hardened command logging is mandatory.
    return "${root}/$room?user=publisher&pass=${grant.token}"
}

/** Experimental foreground-only publisher. Never reports an authoritative live state. */
@Composable
internal fun MobsterCameraPublisher(owner:String,room:MobsterLiveStudioApi.Room,modifier:Modifier,onBack:()->Unit) {
    val context=LocalContext.current
    val lifecycle=LocalLifecycleOwner.current.lifecycle
    val scope=rememberCoroutineScope()
    val account by MobsterSession.accountId.collectAsState()
    val permissions=arrayOf(Manifest.permission.CAMERA,Manifest.permission.RECORD_AUDIO)
    fun permitted()=permissions.all { ContextCompat.checkSelfPermission(context,it)==PackageManager.PERMISSION_GRANTED }
    var permission by remember { mutableStateOf(permitted()) }
    var resumed by remember { mutableStateOf(lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) }
    var surfaceReady by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var finishing by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("Camera and microphone off.") }
    var now by remember { mutableStateOf(Instant.now()) }
    var job by remember { mutableStateOf<Job?>(null) }
    var encoder by remember { mutableStateOf<RtmpCamera2?>(null) }
    var tunnel by remember { mutableStateOf<MobsterLiveRtmpTunnel?>(null) }
    var previewEncoder by remember { mutableStateOf<RtmpCamera2?>(null) }
    var generation by remember { mutableIntStateOf(0) }
    var deadline by remember { mutableLongStateOf(0L) }
    var expiry by remember { mutableStateOf<Instant?>(null) }
    var activeGrant by remember { mutableStateOf<MobsterLiveStudioApi.PublishGrant?>(null) }
    val view=remember(context) { OpenGlView(context) }
    fun stop(message:String) {
        generation++
        job?.cancel()
        job=null
        val old=encoder
        val oldPreview=previewEncoder
        encoder=null
        previewEncoder=null
        tunnel?.close();tunnel=null
        // Stop even if prepare/start failed partway through.
        runCatching { old?.stopStream() }
        runCatching { old?.stopPreview() }
        runCatching { oldPreview?.stopPreview() }
        deadline=0
        expiry=null
        activeGrant=null
        busy=false
        confirm=false
        status=message
    }
    fun newCamera(id:Int)=RtmpCamera2(view,object:ConnectChecker {
        private fun failed() {
            if(generation==id) stop("Connection ended or denied. Start explicitly to retry.")
        }
        override fun onConnectionStarted(url:String) {if(generation==id) status="Connecting securely…"}
        override fun onConnectionSuccess() {if(generation==id) {busy=false;status="Encoder connected · awaiting trusted Live status"}}
        override fun onConnectionFailed(reason:String)=failed()
        override fun onDisconnect()=failed()
        override fun onAuthError()=failed()
        override fun onAuthSuccess() {}
    })
    val launcher=rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        permission=permitted()
        if(!permission) status="Camera and microphone permissions are required."
    }
    DisposableEffect(lifecycle,view) {
        val observer=LifecycleEventObserver { _,_ ->
            resumed=lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
            permission=permitted()
            if(!resumed) stop("Stopped on backgrounding. Start explicitly to reconnect.")
        }
        val callback=object:SurfaceHolder.Callback {
            override fun surfaceCreated(holder:SurfaceHolder) {surfaceReady=true}
            override fun surfaceChanged(holder:SurfaceHolder,format:Int,width:Int,height:Int) {surfaceReady=holder.surface.isValid}
            override fun surfaceDestroyed(holder:SurfaceHolder) {surfaceReady=false;stop("Camera surface closed.")}
        }
        lifecycle.addObserver(observer)
        view.holder.addCallback(callback)
        surfaceReady=view.holder.surface.isValid
        onDispose {
            lifecycle.removeObserver(observer)
            view.holder.removeCallback(callback)
            stop("Stopped.")
        }
    }
    LaunchedEffect(account) {
        if(account!=owner) stop("Account changed.")
    }
    LaunchedEffect(resumed) {
        if(resumed) while(true) {
            now=Instant.now()
            permission=permitted()
            if((busy || encoder!=null || previewEncoder!=null) && (!permission || account!=owner || !now.isBefore(room.end) ||
                (deadline>0 && SystemClock.elapsedRealtime()>=deadline) ||
                expiry?.let { !now.isBefore(it) }==true)) stop("Broadcast permission or lease ended.")
            delay(500)
        }
    }
    LaunchedEffect(encoder,activeGrant,resumed,account) {
        if (room.ephemeral && encoder!=null && activeGrant!=null && resumed && account==owner) {
            val id=generation
            while(generation==id) {
                try {
                    val latest=MobsterLiveStudioApi.dashboard(owner).rooms.firstOrNull { it.id==room.id }
                    if(generation!=id) break
                    if(latest==null || latest.state in setOf("ended","cancelled")) {
                        stop("Live session ended.")
                        break
                    }
                    if(latest.state=="broadcasting" && latest.heartbeat?.let { it.isAfter(Instant.now().minusSeconds(90)) }==true)
                        status="Live · media confirmed by server"
                    else status="Waiting for confirmed Live status"
                } catch(e:CancellationException) {throw e}
                catch(_:Exception) { if(generation==id) status="Waiting for confirmed Live status" }
                delay(5_000)
            }
        }
    }
    val canStart=resumed && account==owner && surfaceReady && permission && !busy && !finishing && encoder==null &&
        now.isBefore(room.end) && !now.isBefore(room.start.minusSeconds(120)) &&
        (!room.ephemeral || previewEncoder!=null)
    Column(modifier.fillMaxWidth(),verticalArrangement=Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth()) {
            Text(if(room.ephemeral) "Go live" else "Camera broadcast · test",Modifier.weight(1f),style=MaterialTheme.typography.titleLarge)
            TextButton(onClick={stop("Stopped.");onBack()}) {Text("Back")}
        }
        Text(room.title)
        Text(status)
        AndroidView(factory={view},modifier=Modifier.weight(1f).fillMaxWidth())
        Text(if(room.ephemeral) "Foreground only. No video archive or replay. Maximum session: 10 minutes."
            else "Foreground only. A connected encoder does not confirm public Live status. Maximum session: 10 minutes.")
        if(!permission) Button(enabled=resumed && account==owner,onClick={launcher.launch(permissions)}) {Text("Allow camera and microphone")}
        if(room.ephemeral && previewEncoder==null && encoder==null && !busy && !finishing)
            TextButton(enabled=resumed && account==owner && permission && surfaceReady && now.isBefore(room.end),onClick={
                try {
                    val preview=newCamera(generation+1)
                    previewEncoder=preview
                    // Camera only; audio preparation and network credential occur after Go live.
                    preview.startPreview()
                    status="Local camera preview · not broadcasting"
                } catch(_:Exception) { stop("Could not open camera preview.") }
            }) {Text("Start preview")}
        Row(horizontalArrangement=Arrangement.spacedBy(8.dp)) {
            Button(enabled=canStart,onClick={confirm=true}) {Text(if(room.ephemeral) "Go live" else "Start broadcast")}
            OutlinedButton(enabled=!finishing && (room.ephemeral || busy || encoder!=null),onClick={
                val grant=activeGrant
                stop("Capture stopped locally.")
                val stoppedGeneration=generation
                if(room.ephemeral && MobsterSession.accountId.value==owner) {
                    finishing=true
                    status="Capture stopped. Ending live session…"
                    scope.launch {
                        try {
                            MobsterLiveStudioApi.action(owner,room.id,"finish")
                            if(generation==stoppedGeneration) { status="Live ended. No replay."; onBack() }
                        } catch(e:CancellationException) {throw e}
                        catch(_:Exception) {
                            if(generation==stoppedGeneration) status="Capture stopped; server finish unconfirmed. Lease expires automatically."
                        } finally { finishing=false }
                    }
                } else if(grant!=null && MobsterSession.accountId.value==owner) {
                    status="Capture stopped. Revoking this session…"
                    scope.launch {
                        try {
                            val matched=MobsterLiveStudioApi.revokeSession(owner,grant)
                            if(generation==stoppedGeneration) status=if(matched)
                                "Capture stopped; session revoked." else "Capture stopped; session already replaced or revoked."
                        } catch(e:CancellationException) {throw e}
                        catch(_:Exception) {
                            if(generation==stoppedGeneration) status="Capture stopped; remote revocation unconfirmed. Lease expires automatically."
                        }
                    }
                }
            }) {Text(if(room.ephemeral) "Finish" else "Stop")}
        }
    }
    if(confirm) AlertDialog(onDismissRequest={confirm=false},title={Text(if(room.ephemeral) "Go live?" else "Start test broadcast?")},
        text={Text(if(room.ephemeral) "Your camera and microphone will broadcast to authorized viewers. No video recording or replay is created."
            else "Camera and microphone will send media to the configured test host. This rotates the previous publisher credential. Only use an authorized test room.")},
        confirmButton={TextButton(enabled=canStart,onClick={
            confirm=false
            busy=true
            status="Requesting publisher access…"
            val id=++generation
            job=scope.launch {
                try {
                    if(BuildConfig.MOBSTER_LIVE_WSS_ORIGIN.isNotBlank()) {
                        status="Preparing the private media server…"
                        withContext(Dispatchers.IO) {
                            MobsterLiveWssEndpoint.remote(BuildConfig.MOBSTER_LIVE_WSS_ORIGIN,
                                BuildConfig.MOBSTER_LIVE_HLS_ORIGIN,room.id)
                            val healthClient=okhttp3.OkHttpClient.Builder().followRedirects(false)
                                .followSslRedirects(false).callTimeout(75,java.util.concurrent.TimeUnit.SECONDS).build()
                            try {
                                healthClient.newCall(okhttp3.Request.Builder()
                                    .url(BuildConfig.MOBSTER_LIVE_HLS_ORIGIN+"/ready").build()).execute().use { response ->
                                    check(response.isSuccessful)
                                    val raw=response.body?.byteStream()?.use { source ->
                                        val out=java.io.ByteArrayOutputStream()
                                        val buffer=ByteArray(1024)
                                        while(true) {
                                            val n=source.read(buffer)
                                            if(n<0) break
                                            check(out.size()+n<=4096)
                                            out.write(buffer,0,n)
                                        }
                                        out.toByteArray()
                                    } ?: error("empty media readiness")
                                    val ready=org.json.JSONObject(raw.toString(Charsets.UTF_8))
                                    check(ready.optString("status")=="ready" &&
                                        ready.optString("mode")=="guarded-pilot" &&
                                        !ready.optBoolean("recording",true))
                                }
                            } finally {
                                healthClient.dispatcher.executorService.shutdown()
                                healthClient.connectionPool.evictAll()
                            }
                        }
                        currentCoroutineContext().ensureActive()
                        check(generation==id && MobsterSession.accountId.value==owner && permitted())
                    }
                    val requestedAt=SystemClock.elapsedRealtime()
                    val grant=MobsterLiveStudioApi.issue(owner,room.id,nativeCamera=true)
                    currentCoroutineContext().ensureActive()
                    check(generation==id && MobsterSession.accountId.value==owner && permitted() &&
                        lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED) && view.holder.surface.isValid)
                    deadline=requestedAt+600_000L
                    expiry=grant.expiry
                    activeGrant=grant
                    check(Instant.now().isBefore(grant.expiry) && SystemClock.elapsedRealtime()<deadline)
                    val camera=previewEncoder ?: newCamera(id)
                    encoder=camera
                    previewEncoder=null
                    camera.setVideoCodec(VideoCodec.H264)
                    camera.setAudioCodec(AudioCodec.AAC)
                    camera.getStreamClient().apply {
                        setSocketType(SocketType.JAVA)
                        setTlsHostVerification(true)
                        setLogs(false)
                        setReTries(0)
                        setSocketTimeout(5_000L)
                    }
                    check(camera.prepareVideo(640,480,24,800_000,2,90))
                    check(camera.prepareAudio(64_000,32_000,false))
                    val target=if(BuildConfig.MOBSTER_LIVE_WSS_ORIGIN.isNotBlank()) {
                        val bridge=MobsterLiveRtmpTunnel(BuildConfig.MOBSTER_LIVE_WSS_ORIGIN,
                            BuildConfig.MOBSTER_LIVE_HLS_ORIGIN,room.id,grant.token,grant.expiry) {
                            scope.launch { if(generation==id) stop("Secure media tunnel closed.") }
                        }
                        tunnel=bridge
                        bridge.encoderEndpoint
                    } else endpoint(room.id,grant)
                    camera.startStream(target)
                } catch(e:CancellationException) {throw e}
                catch(_:Exception) {if(generation==id) stop("Could not start authorized broadcast.")}
            }
        }) {Text("Start")}},
        dismissButton={TextButton(onClick={confirm=false}){Text("Cancel")}})
}
