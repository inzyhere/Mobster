package com.inzyhere.universalvideoextractor

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.CameraSelector
import androidx.camera.core.CameraState
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.background
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.clip
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.Observer
import androidx.lifecycle.compose.LocalLifecycleOwner
import java.time.Instant
import kotlinx.coroutines.delay

/** Explicit local preview: no audio capture, recording, credentials or network transport. */
@Composable
internal fun MobsterLiveCameraPreview(owner:String,room:MobsterLiveStudioApi.Room,modifier:Modifier=Modifier,
                                     onBack:()->Unit) {
    val context=LocalContext.current
    val lifecycleOwner=LocalLifecycleOwner.current
    val lifecycle=lifecycleOwner.lifecycle
    val account by MobsterSession.accountId.collectAsState()
    fun permitted()=ContextCompat.checkSelfPermission(context,Manifest.permission.CAMERA)==PackageManager.PERMISSION_GRANTED
    var permission by remember { mutableStateOf(permitted()) }
    var resumed by remember(lifecycle) { mutableStateOf(lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) }
    var requested by remember { mutableStateOf(false) }
    var active by remember { mutableStateOf(false) }
    var front by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var now by remember { mutableStateOf(Instant.now()) }
    var cameraReady by remember { mutableStateOf(false) }
    val view=remember(context) {
        PreviewView(context).apply {
            implementationMode=PreviewView.ImplementationMode.COMPATIBLE
            scaleType=PreviewView.ScaleType.FIT_CENTER
        }
    }
    val launcher=rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        permission=granted
        requested=false
        // Never start capture merely as a side effect of permission consent.
        if(!granted) error="Camera permission was not granted."
    }
    DisposableEffect(lifecycle) {
        val observer=LifecycleEventObserver { _,_ ->
            resumed=lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
            permission=permitted()
            if(!resumed) {
                active=false
                cameraReady=false
            }
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    LaunchedEffect(resumed) {
        if(resumed) while(true) {
            now=Instant.now()
            permission=permitted()
            if(!permission || !now.isBefore(room.end)) active=false
            delay(1000L)
        }
    }
    val allowed=account==owner && resumed && permission && now.isBefore(room.end)
    DisposableEffect(active,allowed,front,lifecycleOwner,view) {
        cameraReady=false
        if(!active || !allowed) {
            onDispose {}
        } else {
            val executor=ContextCompat.getMainExecutor(context)
            val future=ProcessCameraProvider.getInstance(context)
            val preview=Preview.Builder().build()
            var provider:ProcessCameraProvider?=null
            var cameraState:androidx.lifecycle.LiveData<CameraState>?=null
            var disposed=false
            val observer=Observer<CameraState> { state ->
                if(!disposed) {
                    cameraReady=state.type==CameraState.Type.OPEN && state.error==null
                    if(state.error!=null) {
                        error="Camera unavailable. Stop and retry."
                        active=false
                    }
                }
            }
            future.addListener({
                if(!disposed && active && MobsterSession.accountId.value==owner &&
                    permitted() && lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED) &&
                    Instant.now().isBefore(room.end)) {
                    try {
                        val p=future.get()
                        provider=p
                        val selector=if(front) CameraSelector.DEFAULT_FRONT_CAMERA else CameraSelector.DEFAULT_BACK_CAMERA
                        if(!p.hasCamera(selector)) {
                            error="Selected camera is unavailable. Try the other camera."
                            active=false
                        } else {
                            preview.setSurfaceProvider(view.surfaceProvider)
                            val camera=p.bindToLifecycle(lifecycleOwner,selector,preview)
                            cameraState=camera.cameraInfo.cameraState
                            cameraState?.observe(lifecycleOwner,observer)
                        }
                    } catch(_:Exception) {
                        error="Could not open camera. Stop other camera apps and retry."
                        active=false
                    }
                }
            },executor)
            onDispose {
                disposed=true
                cameraState?.removeObserver(observer)
                // Release only this use case, never another feature's camera.
                provider?.unbind(preview)
                preview.setSurfaceProvider(null)
                cameraReady=false
            }
        }
    }
    Column(modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md),
        verticalArrangement=Arrangement.spacedBy(8.dp)) {
        CreationHeader("Camera preview", { active = false; onBack() })
        Box(Modifier.weight(1f).fillMaxWidth().clip(RoundedCornerShape(12.dp))
            .background(MaterialTheme.colorScheme.surfaceVariant), contentAlignment=Alignment.Center) {
            if(active && allowed) {
                AndroidView(factory={view},modifier=Modifier.fillMaxSize())
                if(!cameraReady) CircularProgressIndicator()
            } else Text(if(!now.isBefore(room.end)) "Room schedule ended." else "Camera is off.")
            Surface(Modifier.align(Alignment.TopStart).padding(10.dp),
                color = MaterialTheme.colorScheme.background.copy(alpha = .96f),
                shape = RoundedCornerShape(6.dp)) {
                Text("Local only · Microphone off", Modifier.padding(8.dp),
                    style = MaterialTheme.typography.labelSmall)
            }
        }
        CreationCreatorIdentity(owner)
        Text(room.title.ifBlank {"Live room"},style=MaterialTheme.typography.titleMedium)
        Text("Not broadcasting", style = MaterialTheme.typography.labelMedium)
        if(error.isNotBlank()) Text(error,color=MaterialTheme.colorScheme.error,style=MaterialTheme.typography.bodySmall)
        Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.spacedBy(8.dp)) {
            if(!permission) Button(enabled=resumed && !requested && account==owner,onClick={
                error=""
                requested=true
                launcher.launch(Manifest.permission.CAMERA)
            }) {Text("Allow camera")}
            else Button(enabled=allowed,onClick={error="";active=!active}) {
                Text(if(active) "Stop preview" else "Start preview")
            }
            OutlinedButton(enabled=resumed && account==owner,onClick={error="";front=!front}) {
                Text(if(front) "Rear camera" else "Front camera")
            }
        }
        Text("Broadcast transport is not enabled. Use the authorized external encoder flow for the local pilot.",
            style=MaterialTheme.typography.bodySmall)
    }
}
