package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.common.PlaybackException
import androidx.annotation.OptIn
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView
import coil.compose.AsyncImage
import coil.request.CachePolicy
import coil.request.ImageRequest
import kotlinx.coroutines.CancellationException
import org.json.JSONObject

/** Isolated reviewer preview: no public playback history, recommendations or download actions. */
@OptIn(UnstableApi::class)
@Composable
internal fun MobsterModeratorPreview(owner: String, asset: String, onDismiss: () -> Unit) {
    val context = LocalContext.current
    val active by MobsterSession.accountId.collectAsState()
    var grant by remember(owner,asset) { mutableStateOf<JSONObject?>(null) }
    var busy by remember(owner,asset) { mutableStateOf(true) }
    var failed by remember(owner,asset) { mutableStateOf(false) }
    var revision by remember(owner,asset) { mutableIntStateOf(0) }
    LaunchedEffect(active) { if (active != owner) onDismiss() }
    LaunchedEffect(owner,asset,revision) {
        grant = null
        busy = true
        failed = false
        try {
            val result = MobsterSession.authenticated("POST","/moderation/preview/" + Uri.encode(asset),expectedId = owner)
            val url = Uri.parse(result.getString("url"))
            check(result.getString("assetId") == asset && url.scheme == "https" &&
                !url.host.isNullOrBlank() && url.userInfo == null && url.fragment == null)
            if (MobsterSession.accountId.value == owner) grant = result
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { failed = true }
        finally { busy = false }
    }
    AlertDialog(onDismissRequest = onDismiss, title = { Text("Moderator preview") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Restricted review only. No download or sharing. Safety clearance does not establish content suitability.",
                    style = MaterialTheme.typography.bodySmall)
                if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (active == owner && !failed) grant?.let { media ->
                    val source = media.getString("url")
                    if (media.getString("mediaType") == "image") {
                        AsyncImage(model = ImageRequest.Builder(context).data(source)
                            .size(1024).diskCachePolicy(CachePolicy.DISABLED)
                            .memoryCachePolicy(CachePolicy.DISABLED).networkCachePolicy(CachePolicy.DISABLED).build(),
                            contentDescription = "Review image", modifier = Modifier.fillMaxWidth().heightIn(max = 320.dp),
                            onError = { failed = true })
                    } else {
                        ForegroundMedia(asset) { player ->
                        DisposableEffect(player, source) {
                            player.playWhenReady = false
                            player.setMediaSource(androidx.media3.exoplayer.source.DefaultMediaSourceFactory(context)
                                .createMediaSource(MediaItem.Builder().setUri(source)
                                    .setMimeType(media.optString("mimeType")).build()))
                            val listener = object : Player.Listener {
                                override fun onPlayerError(error: PlaybackException) { failed = true }
                            }
                            player.addListener(listener)
                            player.prepare()
                            onDispose { player.removeListener(listener) }
                        }
                        AndroidView(factory = { PlayerView(it).apply { useController = true } },
                            update = { MobsterVideoSurface.attach(it, player, MobsterVideoSurface.Role.RESTRICTED) },
                            modifier = Modifier.fillMaxWidth().height(220.dp),
                            onRelease = { MobsterVideoSurface.detach(it) })
                        }
                    }
                }
                if (failed) {
                    Text("Preview unavailable or expired.",color = MaterialTheme.colorScheme.error)
                    TextButton(onClick = { revision++ }) { Text("Retry") }
                }
            }
        }, confirmButton = { TextButton(onClick = onDismiss) { Text("Close") } })
}
