package com.inzyhere.universalvideoextractor

import android.annotation.SuppressLint
import android.net.Uri
import android.os.Bundle
import android.view.ViewGroup
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.Pause
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Replay
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.unit.dp
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.MergingMediaSource
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.ui.PlayerView
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONObject

class VideoPlayerActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val url = intent.getStringExtra(EXTRA_PLAYER_URL).orEmpty()
        val title = intent.getStringExtra(EXTRA_PLAYER_TITLE).orEmpty().ifBlank { "Now playing" }
        if (!isValidPlayerUrl(url)) {
            finish()
            return
        }

        var historyRecorded = false
        val historyEntry = WatchHistoryEntry(
            url = url,
            title = title,
            thumbnail = intent.getStringExtra(EXTRA_PLAYER_THUMBNAIL).orEmpty(),
            uploader = intent.getStringExtra(EXTRA_PLAYER_UPLOADER).orEmpty(),
            platform = intent.getStringExtra(EXTRA_PLAYER_PLATFORM).orEmpty().ifBlank { "Video" }
        )
        setContent {
            val dark = getSharedPreferences("vidzap_settings", 0).getBoolean("dark_mode", false)
            VidzapTheme(dark) {
                PlayerScreen(
                    url = url,
                    title = title,
                    youtubeId = youtubeVideoId(url),
                    onBack = { finish() },
                    onPlaybackStarted = {
                        if (!historyRecorded) {
                            WatchHistoryStore.record(this, historyEntry)
                            FeedEngagement.record(this, "watch_start", url, title,
                                historyEntry.uploader, historyEntry.platform)
                            historyRecorded = true
                        }
                    },
                    onDownload = {
                        startActivity(android.content.Intent(this, SearchActivity::class.java).apply {
                            putExtra(SearchActivity.EXTRA_ANALYZE_URL, url)
                        })
                    }
                )
            }
        }
    }

    companion object {
        const val EXTRA_PLAYER_URL = "com.inzyhere.mobster.PLAYER_URL"
        const val EXTRA_PLAYER_TITLE = "com.inzyhere.mobster.PLAYER_TITLE"
        const val EXTRA_PLAYER_THUMBNAIL = "com.inzyhere.mobster.PLAYER_THUMBNAIL"
        const val EXTRA_PLAYER_UPLOADER = "com.inzyhere.mobster.PLAYER_UPLOADER"
        const val EXTRA_PLAYER_PLATFORM = "com.inzyhere.mobster.PLAYER_PLATFORM"
    }
}

private fun youtubeVideoId(raw: String): String? {
    val uri = runCatching { Uri.parse(raw) }.getOrNull() ?: return null
    val host = uri.host?.lowercase().orEmpty()
    return when {
        host == "youtu.be" -> uri.lastPathSegment
        host.endsWith("youtube.com") && uri.path == "/watch" -> uri.getQueryParameter("v")
        host.endsWith("youtube.com") && uri.path?.startsWith("/shorts/") == true -> uri.pathSegments.getOrNull(1)
        host.endsWith("youtube.com") && uri.path?.startsWith("/embed/") == true -> uri.pathSegments.getOrNull(1)
        else -> null
    }?.takeIf { it.matches(Regex("[A-Za-z0-9_-]{6,20}")) }
}

@Composable
private fun PlayerScreen(
    url: String,
    title: String,
    youtubeId: String?,
    onBack: () -> Unit,
    onPlaybackStarted: () -> Unit,
    onDownload: () -> Unit
) {
    val context = LocalContext.current
    Column(Modifier.fillMaxSize()) {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            IconButton(onClick = onBack) { Icon(Icons.Outlined.ArrowBack, contentDescription = "Back") }
            Text(title, Modifier.weight(1f), style = MaterialTheme.typography.titleMedium, maxLines = 2)
        }
        ResolvedMediaPlayer(
            url,
            Modifier.fillMaxWidth().height(if (youtubeId != null) 230.dp else 270.dp),
            onPlaybackStarted
        )
        Column(
            Modifier.weight(1f).fillMaxWidth().padding(18.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Text(
                "Mobster native player",
                style = MaterialTheme.typography.titleSmall,
                color = MaterialTheme.colorScheme.onSurface
            )
            Text(
                "Playback and download availability depends on what the source makes accessible.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Spacer(Modifier.weight(1f))
            Button(onClick = onDownload, modifier = Modifier.fillMaxWidth().height(52.dp),
                shape = RoundedCornerShape(16.dp)) {
                Icon(Icons.Outlined.Download, contentDescription = null)
                Text("  Check download options")
            }
            OutlinedButton(onClick = onBack, modifier = Modifier.fillMaxWidth()) { Text("Close player") }
        }
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
private fun YouTubeCustomPlayer(videoId: String, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    var webView by remember(videoId) { mutableStateOf<WebView?>(null) }
    var playing by remember(videoId) { mutableStateOf(false) }
    Column(modifier) {
        AndroidView(
            modifier = Modifier.fillMaxWidth().weight(1f),
            factory = { context ->
                WebView(context).apply {
                    webView = this
                    layoutParams = ViewGroup.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT
                    )
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.mediaPlaybackRequiresUserGesture = true
                    webChromeClient = WebChromeClient()
                    webViewClient = WebViewClient()
                    val html = """
                        <!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
                        <style>html,body,#player{margin:0;width:100%;height:100%;background:#000;overflow:hidden}</style></head>
                        <body><div id="player"></div>
                        <script>
                        var mobsterPlayer;
                        function onYouTubeIframeAPIReady(){
                          mobsterPlayer=new YT.Player('player',{
                            width:'100%',height:'100%',videoId:'$videoId',
                            playerVars:{playsinline:1,controls:1,disablekb:0,rel:0},
                            events:{onReady:function(){window.mobsterReady=true;}}
                          });
                        }
                        function mobsterPlay(){if(mobsterPlayer)mobsterPlayer.playVideo();}
                        function mobsterPause(){if(mobsterPlayer)mobsterPlayer.pauseVideo();}
                        function mobsterReplay(){if(mobsterPlayer){mobsterPlayer.seekTo(0,true);mobsterPlayer.playVideo();}}
                        var tag=document.createElement('script');tag.src='https://www.youtube.com/iframe_api';
                        document.head.appendChild(tag);
                        </script></body></html>
                    """.trimIndent()
                    loadDataWithBaseURL("https://www.youtube-nocookie.com", html, "text/html", "UTF-8", null)
                }
            },
            update = { webView = it }
        )
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center
        ) {
            IconButton(onClick = {
                webView?.evaluateJavascript("mobsterReplay()", null)
                FeedEngagement.record(context, "replay", "https://www.youtube.com/watch?v=$videoId", videoId)
                playing = true
            }) { Icon(Icons.Outlined.Replay, contentDescription = "Replay") }
            IconButton(onClick = {
                if (playing) webView?.evaluateJavascript("mobsterPause()", null)
                else webView?.evaluateJavascript("mobsterPlay()", null)
                playing = !playing
            }) {
                Icon(if (playing) Icons.Outlined.Pause else Icons.Outlined.PlayArrow,
                    contentDescription = if (playing) "Pause" else "Play",
                    modifier = Modifier.size(30.dp))
            }
            Text("Playback controls", style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
    DisposableEffect(videoId) {
        onDispose {
            webView?.apply { stopLoading(); loadUrl("about:blank"); destroy() }
            webView = null
        }
    }
}

@Composable
private fun ResolvedMediaPlayer(pageUrl: String, modifier: Modifier = Modifier, onPlaybackStarted: () -> Unit) {
    val context = LocalContext.current
    var streamUrl by remember(pageUrl) { mutableStateOf("") }
    var videoTrackUrl by remember(pageUrl) { mutableStateOf("") }
    var audioTrackUrl by remember(pageUrl) { mutableStateOf("") }
    var error by remember(pageUrl) { mutableStateOf("") }
    LaunchedEffect(pageUrl) {
        streamUrl = ""
        videoTrackUrl = ""
        audioTrackUrl = ""
        error = ""
        try {
            val raw = withContext(Dispatchers.IO) {
                ensureVidzapPython(context)
                Python.getInstance().getModule("feed_bridge")
                    .callAttr("resolve_playback_url", pageUrl).toString()
            }
            val json = JSONObject(raw)
            if (json.optBoolean("ok")) {
                streamUrl = json.optString("url")
                videoTrackUrl = json.optString("video_url")
                audioTrackUrl = json.optString("audio_url")
            } else error = json.optString("error", "This source did not expose a playable stream.")
        } catch (e: Exception) {
            error = e.message ?: "Could not resolve this video."
        }
    }

    val resolved = streamUrl.isNotBlank() || (videoTrackUrl.isNotBlank() && audioTrackUrl.isNotBlank())
    if (!resolved) {
        Box(modifier, contentAlignment = Alignment.Center) {
            if (error.isBlank()) androidx.compose.material3.CircularProgressIndicator()
            else Text(error, Modifier.padding(18.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    } else {
        val player = remember(streamUrl, videoTrackUrl, audioTrackUrl) { ExoPlayer.Builder(context).build() }
        LaunchedEffect(player) {
            var lastRecordedSecond = 0L
            while (true) {
                if (player.isPlaying) {
                    val second = player.currentPosition / 1000L
                    if (second >= lastRecordedSecond + 5L) {
                        FeedEngagement.record(context, "watch_duration", pageUrl, pageUrl,
                            value = second)
                        lastRecordedSecond = second
                    }
                }
                delay(1000)
            }
        }
        DisposableEffect(player, streamUrl, videoTrackUrl, audioTrackUrl) {
            val listener = object : Player.Listener {
                override fun onIsPlayingChanged(isPlaying: Boolean) {
                    if (isPlaying) onPlaybackStarted()
                }
                override fun onPlaybackStateChanged(playbackState: Int) {
                    if (playbackState == Player.STATE_ENDED) {
                        FeedEngagement.record(context, "watch_complete", pageUrl, pageUrl)
                    }
                }
            }
            player.addListener(listener)
            if (videoTrackUrl.isNotBlank() && audioTrackUrl.isNotBlank()) {
                // Media3 merges the separately delivered video-only and audio-only
                // tracks into one playback timeline; no temporary re-encode is needed.
                val factory = DefaultMediaSourceFactory(context)
                val videoSource = factory.createMediaSource(MediaItem.fromUri(videoTrackUrl))
                val audioSource = factory.createMediaSource(MediaItem.fromUri(audioTrackUrl))
                player.setMediaSource(MergingMediaSource(videoSource, audioSource))
            } else {
                player.setMediaItem(MediaItem.fromUri(streamUrl))
            }
            player.prepare()
            player.playWhenReady = true
            onDispose {
                player.removeListener(listener)
                player.release()
            }
        }
        AndroidView(
            modifier = modifier,
            factory = { ctx -> PlayerView(ctx).apply { this.player = player } },
            update = { it.player = player }
        )
    }
}

private fun isValidPlayerUrl(value: String): Boolean {
    val uri = runCatching { Uri.parse(value) }.getOrNull() ?: return false
    return (uri.scheme.equals("https", true) || uri.scheme.equals("http", true)) && !uri.host.isNullOrBlank()
}
