package com.inzyhere.universalvideoextractor

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.os.IBinder
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.MusicNote
import androidx.compose.material.icons.outlined.Pause
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import androidx.media3.common.Player
import coil.compose.AsyncImage
import kotlinx.coroutines.delay

@Composable
internal fun MobsterPlaybackMiniPlayer(
    onOpen: (String, String, String, Boolean) -> Unit
) {
    val context = LocalContext.current
    var binder by remember { mutableStateOf<MobsterPlaybackService.LocalBinder?>(null) }
    var title by remember { mutableStateOf("") }
    var artwork by remember { mutableStateOf("") }
    var mediaUrl by remember { mutableStateOf("") }
    var audioOnly by remember { mutableStateOf(false) }
    var isPlaying by remember { mutableStateOf(false) }
    var visible by remember { mutableStateOf(false) }

    DisposableEffect(context) {
        val appContext = context.applicationContext
        val connection = object : ServiceConnection {
            override fun onServiceConnected(name: ComponentName, service: IBinder) {
                binder = service as? MobsterPlaybackService.LocalBinder
            }
            override fun onServiceDisconnected(name: ComponentName) { binder = null }
        }
        val bindIntent = Intent(appContext, MobsterPlaybackService::class.java)
            .setAction(MobsterPlaybackService.ACTION_LOCAL_BIND)
        val bound = runCatching {
            appContext.bindService(bindIntent, connection, Context.BIND_AUTO_CREATE)
        }.getOrDefault(false)
        onDispose {
            if (bound) runCatching { appContext.unbindService(connection) }
            binder = null
        }
    }

    LaunchedEffect(binder) {
        val localBinder = binder ?: return@LaunchedEffect
        while (true) {
            val player = localBinder.player
            val item = player.currentMediaItem
            val key = localBinder.currentPlaybackKey
            title = item?.mediaMetadata?.title?.toString().orEmpty()
            artwork = item?.mediaMetadata?.artworkUri?.toString().orEmpty()
            mediaUrl = key
            audioOnly = localBinder.isAudioOnlyPlayback
            isPlaying = player.isPlaying
            visible = item != null && key.isNotBlank() &&
                player.playbackState != androidx.media3.common.Player.STATE_IDLE
            delay(500)
        }
    }

    if (visible) {
        Surface(
            modifier = Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.sm, vertical = MobsterSpacing.xs)
                .clickable {
                    if (audioOnly) {
                        context.startActivity(Intent(context, MobsterAudioPlayerActivity::class.java)
                            .putExtra(MobsterAudioPlayerActivity.EXTRA_ATTACH_ACTIVE, true)
                            .putExtra(VideoPlayerActivity.EXTRA_PLAYER_URL, mediaUrl)
                            .putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, title.ifBlank { "Now playing" })
                            .putExtra(VideoPlayerActivity.EXTRA_PLAYER_THUMBNAIL, artwork))
                    } else onOpen(mediaUrl, title.ifBlank { "Now playing" }, artwork, false)
                },
            shape = RoundedCornerShape(MobsterCorners.card),
            color = MaterialTheme.colorScheme.surfaceVariant,
            tonalElevation = 2.dp
        ) {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.sm, vertical = MobsterSpacing.xs),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)
            ) {
                if (artwork.startsWith("https://") || artwork.startsWith("http://")) {
                    AsyncImage(model = artwork, contentDescription = null,
                        modifier = Modifier.size(44.dp).clip(RoundedCornerShape(8.dp)),
                        contentScale = ContentScale.Crop)
                } else {
                    Surface(modifier = Modifier.size(44.dp), shape = RoundedCornerShape(8.dp),
                        color = MaterialTheme.colorScheme.surface) {
                        Box(contentAlignment = Alignment.Center) {
                            Icon(Icons.Outlined.MusicNote, contentDescription = null)
                        }
                    }
                }
                Column(Modifier.weight(1f)) {
                    Text(if (audioOnly) "NOW PLAYING" else "CONTINUE PLAYING",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text(title.ifBlank { "Mobster playback" }, maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
                }
                IconButton(onClick = {
                    val player = binder?.player ?: return@IconButton
                    if (player.isPlaying) player.pause() else player.play()
                    isPlaying = player.isPlaying
                }) {
                    Icon(if (isPlaying) Icons.Outlined.Pause else Icons.Outlined.PlayArrow,
                        contentDescription = if (isPlaying) "Pause" else "Play")
                }
            }
        }
    }
}

