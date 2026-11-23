package com.inzyhere.universalvideoextractor

import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.weight
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.MediaItem
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView

@UnstableApi
class LocalVideoPlayerActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val mediaUri = intent.getStringExtra(EXTRA_MEDIA_URI)?.let(Uri::parse)
        val title = intent.getStringExtra(EXTRA_MEDIA_TITLE).orEmpty().ifBlank { "Downloaded video" }
        if (mediaUri == null || !mediaUri.scheme.equals("content", true) &&
            !mediaUri.scheme.equals("file", true)
        ) {
            finish()
            return
        }
        val dark = getSharedPreferences("vidzap_settings", MODE_PRIVATE).getBoolean("dark_mode", false)
        setContent {
            VidzapTheme(dark) {
                val context = LocalContext.current
                val lifecycleOwner = LocalLifecycleOwner.current
                val player = remember(mediaUri) {
                    ExoPlayer.Builder(context).build().apply {
                        setMediaItem(MediaItem.fromUri(mediaUri))
                        playWhenReady = true
                        prepare()
                    }
                }
                DisposableEffect(player, lifecycleOwner) {
                    val observer = LifecycleEventObserver { _, event ->
                        if (event == Lifecycle.Event.ON_STOP) {
                            // Downloaded media must not keep playing after the app is backgrounded.
                            player.pause()
                        }
                    }
                    lifecycleOwner.lifecycle.addObserver(observer)
                    onDispose {
                        lifecycleOwner.lifecycle.removeObserver(observer)
                        player.release()
                    }
                }
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    androidx.compose.foundation.layout.Column(Modifier.fillMaxSize()) {
                        Text(
                            title,
                            modifier = Modifier.padding(horizontal = 16.dp, vertical = 12.dp),
                            style = MaterialTheme.typography.titleMedium,
                            maxLines = 1
                        )
                        AndroidView(
                            modifier = Modifier.weight(1f).fillMaxWidth(),
                            factory = { viewContext ->
                                PlayerView(viewContext).apply {
                                    useController = true
                                    this.player = player
                                }
                            },
                            update = { it.player = player }
                        )
                    }
                }
            }
        }
    }

    companion object {
        const val EXTRA_MEDIA_URI = "com.inzyhere.mobster.LOCAL_MEDIA_URI"
        const val EXTRA_MEDIA_TITLE = "com.inzyhere.mobster.LOCAL_MEDIA_TITLE"
    }
}
