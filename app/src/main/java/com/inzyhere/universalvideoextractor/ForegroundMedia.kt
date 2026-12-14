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
internal fun ForegroundMedia(key: String, content: @Composable (ExoPlayer) -> Unit) {
    val app = LocalContext.current.applicationContext
    val state by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    if (!state.isAtLeast(Lifecycle.State.RESUMED)) return
    var binder by remember(key) { mutableStateOf<MobsterPlaybackService.LocalBinder?>(null) }
    DisposableEffect(key) {
        val connection = object : ServiceConnection {
            override fun onServiceConnected(name: ComponentName, service: IBinder) {
                val local = service as MobsterPlaybackService.LocalBinder
                local.beginRestrictedMedia()
                binder = local
            }
            override fun onServiceDisconnected(name: ComponentName) { binder = null }
        }
        val bound = app.bindService(Intent(app, MobsterPlaybackService::class.java)
            .setAction(MobsterPlaybackService.ACTION_LOCAL_BIND), connection, Context.BIND_AUTO_CREATE)
        onDispose {
            binder?.endRestrictedMedia()
            if (bound) app.unbindService(connection)
        }
    }
    binder?.let { content(it.player) }
}
