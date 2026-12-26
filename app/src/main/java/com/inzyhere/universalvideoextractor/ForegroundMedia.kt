package com.inzyhere.universalvideoextractor

import android.content.*
import android.os.IBinder
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer

/** Restricted sources are foreground-only. Never publish their URIs to a session or disk. */
@UnstableApi
@Composable
internal fun ForegroundMedia(key: String, onLost: () -> Unit = {}, content: @Composable (ExoPlayer) -> Unit) {
    val latestOnLost by rememberUpdatedState(onLost)
    val app = LocalContext.current.applicationContext
    val state by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    if (!state.isAtLeast(Lifecycle.State.RESUMED)) return
    val lease = remember(key) { Any() }
    var binder by remember(lease) { mutableStateOf<MobsterPlaybackService.LocalBinder?>(null) }
    DisposableEffect(app, lease) {
        var disposed = false
        var connected: MobsterPlaybackService.LocalBinder? = null
        val connection = object : ServiceConnection {
            override fun onServiceConnected(name: ComponentName, service: IBinder) {
                if (disposed) return
                val local = service as? MobsterPlaybackService.LocalBinder
                if (local == null || !local.beginRestrictedMedia(lease)) {
                    latestOnLost()
                    return
                }
                connected = local
                binder = local
            }
            override fun onServiceDisconnected(name: ComponentName) {
                if (disposed) return
                connected = null
                binder = null
                latestOnLost()
            }
            override fun onNullBinding(name: ComponentName) {
                if (!disposed) latestOnLost()
            }
            override fun onBindingDied(name: ComponentName) {
                if (!disposed) {
                    connected = null
                    binder = null
                    latestOnLost()
                }
            }
        }
        val bound = runCatching {
            app.bindService(Intent(app, MobsterPlaybackService::class.java)
                .setAction(MobsterPlaybackService.ACTION_LOCAL_BIND), connection, Context.BIND_AUTO_CREATE)
        }.getOrDefault(false)
        if (!bound) latestOnLost()
        onDispose {
            disposed = true
            connected?.endRestrictedMedia(lease)
            connected = null
            if (bound) app.unbindService(connection)
        }
    }
    binder?.let { local ->
        val owner by local.restrictedMediaOwner.collectAsState()
        if (owner === lease) content(local.player) else LaunchedEffect(lease) { latestOnLost() }
    }
}
