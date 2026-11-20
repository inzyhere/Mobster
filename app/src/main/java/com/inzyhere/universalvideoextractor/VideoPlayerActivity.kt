package com.inzyhere.universalvideoextractor

import android.annotation.SuppressLint
import android.app.Activity
import android.app.PictureInPictureParams
import android.content.pm.ActivityInfo
import android.os.Build
import android.util.Rational
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.os.IBinder
import android.view.View
import android.net.Uri
import android.media.AudioManager
import android.os.Bundle
import android.view.ViewGroup
import android.widget.Toast
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.clickable
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.Fullscreen
import androidx.compose.material.icons.outlined.FullscreenExit
import androidx.compose.material.icons.outlined.ClosedCaption
import androidx.compose.material.icons.outlined.VolumeOff
import androidx.compose.material.icons.outlined.VolumeUp
import androidx.compose.material.icons.outlined.Pause
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Replay
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.TextButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material.icons.outlined.Forward10
import androidx.compose.material.icons.outlined.Replay10
import androidx.compose.material3.Slider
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
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.dp
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.MergingMediaSource
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.ui.PlayerView
import androidx.media3.ui.TrackSelectionDialogBuilder
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlin.math.abs
import kotlin.math.roundToInt
import org.json.JSONObject

class VideoPlayerActivity : ComponentActivity() {
    override fun onUserLeaveHint() {
        super.onUserLeaveHint()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && MobsterPlaybackService.isPlaying) {
            runCatching {
                enterPictureInPictureMode(
                    PictureInPictureParams.Builder().setAspectRatio(Rational(16, 9)).build()
                )
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val url = intent.getStringExtra(EXTRA_PLAYER_URL).orEmpty()
        val title = intent.getStringExtra(EXTRA_PLAYER_TITLE).orEmpty().ifBlank { "Now playing" }
        val requestHeadersJson = intent.getStringExtra(EXTRA_PLAYER_HEADERS).orEmpty()
        val recommendationSurface = intent.getStringExtra(EXTRA_PLAYER_SURFACE)
            ?.takeIf { it == "shorts" } ?: "home"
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
                    requestHeadersJson = requestHeadersJson,
                    uploader = historyEntry.uploader,
                    platform = historyEntry.platform,
                    recommendationSurface = recommendationSurface,
                    onBack = { finish() },
                    onPlaybackStarted = {
                        if (!historyRecorded) {
                            WatchHistoryStore.record(this, historyEntry)
                            FeedEngagement.record(this, "watch_start", url, title,
                                historyEntry.uploader, historyEntry.platform,
                                surface = recommendationSurface)
                            historyRecorded = true
                        }
                    },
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
        const val EXTRA_PLAYER_HEADERS = "com.inzyhere.mobster.PLAYER_HEADERS"
        const val EXTRA_PLAYER_SURFACE = "com.inzyhere.mobster.PLAYER_SURFACE"
    }
}

private fun youtubeVideoId(raw: String): String? {
    val uri = runCatching { Uri.parse(raw) }.getOrNull() ?: return null
    val host = uri.host?.lowercase()?.removePrefix("www.").orEmpty()
    val isYouTubeHost = host == "youtube.com" || host.endsWith(".youtube.com") ||
        host == "youtube-nocookie.com" || host.endsWith(".youtube-nocookie.com")
    return when {
        host == "youtu.be" -> uri.lastPathSegment
        isYouTubeHost && uri.path == "/watch" -> uri.getQueryParameter("v")
        isYouTubeHost && uri.path?.startsWith("/shorts/") == true -> uri.pathSegments.getOrNull(1)
        isYouTubeHost && uri.path?.startsWith("/embed/") == true -> uri.pathSegments.getOrNull(1)
        else -> null
    }?.takeIf { it.matches(Regex("[A-Za-z0-9_-]{6,20}")) }
}

@Composable
private fun PlayerScreen(
    url: String,
    title: String,
    youtubeId: String?,
    requestHeadersJson: String,
    uploader: String,
    platform: String,
    recommendationSurface: String,
    onBack: () -> Unit,
    onPlaybackStarted: () -> Unit
) {
    val context = LocalContext.current
    var showDownloadOptions by remember(url) { mutableStateOf(false) }
    var fullscreen by remember(url) { mutableStateOf(false) }
    var description by remember(url) { mutableStateOf("") }
    var descriptionExpanded by remember(url) { mutableStateOf(false) }

    // Do not force a configuration/orientation change for fullscreen. Keep the
    // exact same player composable mounted while its viewport changes size;
    // recreating it here used to tear down/re-resolve the stream and flash white.
    DisposableEffect(fullscreen) {
        val window = (context as? Activity)?.window
        val decor = window?.decorView
        if (fullscreen) {
            decor?.systemUiVisibility = (View.SYSTEM_UI_FLAG_FULLSCREEN
                or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                or View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION)
        } else {
            decor?.systemUiVisibility = View.SYSTEM_UI_FLAG_VISIBLE
        }
        onDispose {
            decor?.systemUiVisibility = View.SYSTEM_UI_FLAG_VISIBLE
        }
    }

    Box(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize()) {
            if (!fullscreen) {
                Row(
                    Modifier.fillMaxWidth().statusBarsPadding().padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.sm),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    IconButton(onClick = onBack) { Icon(Icons.Outlined.ArrowBack, contentDescription = "Back") }
                    Text(title, Modifier.weight(1f), style = MaterialTheme.typography.titleMedium, maxLines = 2)
                    IconButton(onClick = { fullscreen = true }) { Text("⛶", style = MaterialTheme.typography.titleLarge) }
                }
            }

            // A single stable player instance serves compact and fullscreen layouts.
            Box(
                modifier = if (fullscreen) Modifier.fillMaxSize()
                    else Modifier.fillMaxWidth().aspectRatio(16f / 9f)
            ) {
                if (youtubeId != null) {
                    // Use YouTube's official embedded player for playback. The
                    // yt-dlp resolver remains the download/metadata path, but a
                    // PO-token or anti-bot challenge must not prevent ordinary
                    // playback when YouTube permits its embed player.
                    YouTubeCustomPlayer(
                        videoId = youtubeId,
                        modifier = Modifier.fillMaxSize(),
                        onPlaybackStarted = onPlaybackStarted,
                        isFullscreen = fullscreen,
                        onToggleFullscreen = { fullscreen = !fullscreen }
                    )
                } else {
                    ResolvedMediaPlayer(
                        pageUrl = url,
                        mediaTitle = title,
                        requestHeadersJson = requestHeadersJson,
                        modifier = Modifier.fillMaxSize(),
                        uploader = uploader,
                        platform = platform,
                        recommendationSurface = recommendationSurface,
                        onPlaybackStarted = onPlaybackStarted,
                        isFullscreen = fullscreen,
                        onToggleFullscreen = { fullscreen = !fullscreen }
                    ) { description = it }
                }

                if (fullscreen) {
                    Surface(
                        modifier = Modifier.align(Alignment.TopEnd).statusBarsPadding().padding(MobsterSpacing.md),
                        shape = RoundedCornerShape(50),
                        color = MaterialTheme.colorScheme.surface.copy(alpha = .82f)
                    ) {
                        IconButton(onClick = { fullscreen = false }) {
                            Text("×", style = MaterialTheme.typography.titleLarge)
                        }
                    }
                }
            }

            if (!fullscreen) {
                Column(
                    Modifier.weight(1f).fillMaxWidth().navigationBarsPadding().padding(MobsterSpacing.md),
                    verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    Text(title, style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.onSurface)
                    if (uploader.isNotBlank()) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp)
                        ) {
                            Surface(
                                modifier = Modifier.size(40.dp),
                                shape = RoundedCornerShape(50),
                                color = MaterialTheme.colorScheme.surfaceVariant
                            ) {
                                Box(contentAlignment = Alignment.Center) {
                                    Text(
                                        uploader.first().uppercase(),
                                        style = MaterialTheme.typography.titleMedium,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant
                                    )
                                }
                            }
                            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Text(uploader, style = MaterialTheme.typography.titleSmall,
                                    color = MaterialTheme.colorScheme.onSurface)
                                Text(platform, style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                    }
                    if (description.isNotBlank()) {
                        Text(
                            description,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = if (descriptionExpanded) Int.MAX_VALUE else 4
                        )
                        if (description.length > 180) {
                            Text(
                                if (descriptionExpanded) "Show less" else "Show more",
                                modifier = Modifier.clickable { descriptionExpanded = !descriptionExpanded },
                                style = MaterialTheme.typography.labelLarge,
                                color = MaterialTheme.colorScheme.primary
                            )
                        }
                    } else {
                        Text(
                            "Description isn't available from this source.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    Spacer(Modifier.weight(1f))
                    Button(
                        onClick = { showDownloadOptions = true },
                        modifier = Modifier.fillMaxWidth().height(52.dp),
                        shape = RoundedCornerShape(16.dp)
                    ) {
                        Icon(Icons.Outlined.Download, contentDescription = null)
                        Text("  Check download options")
                    }
                    OutlinedButton(onClick = onBack, modifier = Modifier.fillMaxWidth()) {
                        Text("Close player")
                    }
                }
            }
        }
    }

    if (showDownloadOptions) {
        DownloadOptionsSheet(
            url = url,
            mediaTitle = title,
            onDismiss = { showDownloadOptions = false },
            headersJson = requestHeadersJson
        )
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
private fun YouTubeCustomPlayer(
    videoId: String,
    modifier: Modifier = Modifier,
    onPlaybackStarted: () -> Unit,
    isFullscreen: Boolean,
    onToggleFullscreen: () -> Unit
) {
    val context = LocalContext.current
    var webView by remember(videoId) { mutableStateOf<WebView?>(null) }
    var playing by remember(videoId) { mutableStateOf(false) }
    var speedMenuExpanded by remember(videoId) { mutableStateOf(false) }
    var playbackSpeed by remember(videoId) { mutableStateOf(1f) }
    var currentPositionMs by remember(videoId) { mutableStateOf(0L) }
    var totalDurationMs by remember(videoId) { mutableStateOf(0L) }
    var muted by remember(videoId) { mutableStateOf(false) }
    var captionsEnabled by remember(videoId) { mutableStateOf(false) }
    var seeking by remember(videoId) { mutableStateOf(false) }
    var seekDraftMs by remember(videoId) { mutableStateOf(0f) }

    LaunchedEffect(webView) {
        while (true) {
            val activeWebView = webView
            if (activeWebView != null) {
                activeWebView.evaluateJavascript("mobsterGetProgress()") { raw ->
                    val payload = runCatching {
                        org.json.JSONTokener(raw).nextValue() as? String
                    }.getOrNull()
                    val values = payload?.let { runCatching { org.json.JSONArray(it) }.getOrNull() }
                    if (values != null && values.length() >= 2) {
                        val position = (values.optDouble(0, 0.0) * 1000.0).toLong().coerceAtLeast(0L)
                        val duration = (values.optDouble(1, 0.0) * 1000.0).toLong().coerceAtLeast(0L)
                        if (!seeking) currentPositionMs = position
                        totalDurationMs = duration
                    }
                }
            }
            delay(400)
        }
    }

    Box(modifier.fillMaxSize()) {
        AndroidView(
            modifier = Modifier.fillMaxSize(),
            factory = { viewContext ->
                WebView(viewContext).apply {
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
                    addJavascriptInterface(object {
                        @android.webkit.JavascriptInterface
                        fun onPlayerStateChanged(state: Int) {
                            context.mainExecutor.execute {
                                playing = state == 1
                                if (state == 1) onPlaybackStarted()
                            }
                        }

                        @android.webkit.JavascriptInterface
                        fun onPlaybackRateChanged(rate: Float) {
                            context.mainExecutor.execute {
                                if (rate > 0f) playbackSpeed = rate
                            }
                        }

                        @android.webkit.JavascriptInterface
                        fun onCaptionsChanged(enabled: Boolean) {
                            context.mainExecutor.execute { captionsEnabled = enabled }
                        }
                    }, "MobsterBridge")
                    val html = """
                        <!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
                        <style>
                          html,body,#player{margin:0;width:100%;height:100%;background:#000;overflow:hidden}
                          #player-error{display:none;position:absolute;left:0;right:0;bottom:0;padding:12px;
                            background:rgba(0,0,0,.88);color:#fff;font:14px sans-serif;z-index:10}
                        </style></head>
                        <body><div id="player"></div><div id="player-error"></div>
                        <script>
                          var mobsterPlayer;
                          function onYouTubeIframeAPIReady(){
                            mobsterPlayer=new YT.Player('player',{
                              width:'100%',height:'100%',videoId:'$videoId',
                              playerVars:{playsinline:1,controls:0,disablekb:0,rel:0,enablejsapi:1,
                                origin:'https://www.youtube-nocookie.com'},
                              events:{
                                onReady:function(){window.mobsterReady=true;},
                                onStateChange:function(event){MobsterBridge.onPlayerStateChanged(event.data);},
                                onPlaybackRateChange:function(event){MobsterBridge.onPlaybackRateChanged(event.data);},
                                onError:function(event){
                                  var box=document.getElementById('player-error');
                                  if(box){box.textContent='YouTube cannot play this video here (error '+event.data+'). Try opening the original video in YouTube.';box.style.display='block';}
                                }
                              }
                            });
                          }
                          function mobsterPlay(){if(mobsterPlayer)mobsterPlayer.playVideo();}
                          function mobsterPause(){if(mobsterPlayer)mobsterPlayer.pauseVideo();}
                          function mobsterReplay(){if(mobsterPlayer){mobsterPlayer.seekTo(0,true);mobsterPlayer.playVideo();}}
                          function mobsterSeek(seconds){if(mobsterPlayer)mobsterPlayer.seekTo(Math.max(0,seconds),true);}
                          function mobsterSeekRelative(delta){if(mobsterPlayer)mobsterPlayer.seekTo(Math.max(0,mobsterPlayer.getCurrentTime()+delta),true);}
                          function mobsterGetProgress(){
                            if(!mobsterPlayer)return JSON.stringify([0,0]);
                            return JSON.stringify([mobsterPlayer.getCurrentTime()||0,mobsterPlayer.getDuration()||0]);
                          }
                          function mobsterToggleMute(){
                            if(!mobsterPlayer)return false;
                            if(mobsterPlayer.isMuted())mobsterPlayer.unMute();else mobsterPlayer.mute();
                            return mobsterPlayer.isMuted();
                          }
                          function mobsterToggleCaptions(){
                            if(!mobsterPlayer)return 'unavailable';
                            try {
                              var current=mobsterPlayer.getOption('captions','track');
                              if(current&&current.languageCode){
                                mobsterPlayer.unloadModule('captions');
                                return 'off';
                              }
                              mobsterPlayer.loadModule('captions');
                              var applyFirstTrack=function(){
                                try {
                                  var tracks=mobsterPlayer.getOption('captions','tracklist')||[];
                                  if(tracks.length){
                                    mobsterPlayer.setOption('captions','track',tracks[0]);
                                    MobsterBridge.onCaptionsChanged(true);
                                    return true;
                                  }
                                } catch(e) {}
                                return false;
                              };
                              if(applyFirstTrack())return 'on';
                              window.setTimeout(function(){
                                if(!applyFirstTrack())MobsterBridge.onCaptionsChanged(false);
                              },600);
                              return 'loading';
                            } catch(e) {}
                            return 'unavailable';
                          }
                          function mobsterSetPlaybackRate(rate){if(mobsterPlayer)mobsterPlayer.setPlaybackRate(rate);}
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
            Modifier.align(Alignment.TopEnd).statusBarsPadding().padding(MobsterSpacing.xs),
            verticalAlignment = Alignment.CenterVertically
        ) {
            IconButton(onClick = {
                webView?.evaluateJavascript("mobsterToggleMute()") { value ->
                    muted = value.trim() == "true"
                }
            }) {
                Icon(
                    if (muted) Icons.Outlined.VolumeOff else Icons.Outlined.VolumeUp,
                    contentDescription = if (muted) "Unmute" else "Mute",
                    tint = androidx.compose.ui.graphics.Color.White
                )
            }
            IconButton(onClick = {
                webView?.evaluateJavascript("mobsterToggleCaptions()") { value ->
                    val result = runCatching {
                        org.json.JSONTokener(value).nextValue() as? String
                    }.getOrNull()
                    if (result == "on") captionsEnabled = true
                    else if (result == "off") captionsEnabled = false
                    else if (result == "loading") {
                        Toast.makeText(context, "Loading captions…", Toast.LENGTH_SHORT).show()
                    } else Toast.makeText(context, "Captions aren't available for this video.", Toast.LENGTH_SHORT).show()
                }
            }) {
                Icon(
                    Icons.Outlined.ClosedCaption,
                    contentDescription = if (captionsEnabled) "Turn captions off" else "Turn captions on",
                    tint = if (captionsEnabled) MaterialTheme.colorScheme.primary else androidx.compose.ui.graphics.Color.White
                )
            }
        }

        Column(
            Modifier.align(Alignment.BottomCenter).fillMaxWidth()
                .background(androidx.compose.ui.graphics.Color.Black.copy(alpha = .58f))
                .padding(horizontal = MobsterSpacing.sm, vertical = MobsterSpacing.xs)
        ) {
            Slider(
                value = if (seeking) seekDraftMs.coerceIn(0f, totalDurationMs.coerceAtLeast(1L).toFloat())
                    else currentPositionMs.coerceIn(0L, totalDurationMs.coerceAtLeast(1L)).toFloat(),
                onValueChange = {
                    seekDraftMs = it
                    seeking = true
                },
                onValueChangeFinished = {
                    val target = seekDraftMs.coerceAtLeast(0f)
                    webView?.evaluateJavascript("mobsterSeek(${target / 1000f})", null)
                    currentPositionMs = target.toLong()
                    seeking = false
                },
                valueRange = 0f..totalDurationMs.coerceAtLeast(1L).toFloat()
            )
            Row(
                Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Text(
                    "${formatPlayerTime(currentPositionMs)} / ${formatPlayerTime(totalDurationMs)}",
                    color = androidx.compose.ui.graphics.Color.White,
                    style = MaterialTheme.typography.labelSmall
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = {
                        webView?.evaluateJavascript("mobsterSeekRelative(-10)", null)
                    }) {
                        Icon(Icons.Outlined.Replay10, contentDescription = "Back 10 seconds",
                            tint = androidx.compose.ui.graphics.Color.White)
                    }
                    IconButton(onClick = {
                        if (playing) webView?.evaluateJavascript("mobsterPause()", null)
                        else {
                            webView?.evaluateJavascript("mobsterPlay()", null)
                            onPlaybackStarted()
                        }
                    }) {
                        Icon(
                            if (playing) Icons.Outlined.Pause else Icons.Outlined.PlayArrow,
                            contentDescription = if (playing) "Pause" else "Play",
                            tint = androidx.compose.ui.graphics.Color.White,
                            modifier = Modifier.size(28.dp)
                        )
                    }
                    IconButton(onClick = {
                        webView?.evaluateJavascript("mobsterSeekRelative(10)", null)
                    }) {
                        Icon(Icons.Outlined.Forward10, contentDescription = "Forward 10 seconds",
                            tint = androidx.compose.ui.graphics.Color.White)
                    }
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box {
                        TextButton(onClick = { speedMenuExpanded = true }) {
                            Text("${playbackSpeed}×", color = androidx.compose.ui.graphics.Color.White)
                        }
                        DropdownMenu(
                            expanded = speedMenuExpanded,
                            onDismissRequest = { speedMenuExpanded = false }
                        ) {
                            listOf(0.5f, 0.75f, 1f, 1.25f, 1.5f, 1.75f, 2f).forEach { speed ->
                                DropdownMenuItem(
                                    text = { Text(if (speed == 1f) "Normal" else "${speed}×") },
                                    onClick = {
                                        playbackSpeed = speed
                                        speedMenuExpanded = false
                                        webView?.evaluateJavascript("mobsterSetPlaybackRate(${speed})", null)
                                    }
                                )
                            }
                        }
                    }
                    IconButton(onClick = onToggleFullscreen) {
                        Icon(
                            if (isFullscreen) Icons.Outlined.FullscreenExit else Icons.Outlined.Fullscreen,
                            contentDescription = if (isFullscreen) "Exit fullscreen" else "Enter fullscreen",
                            tint = androidx.compose.ui.graphics.Color.White
                        )
                    }
                    TextButton(onClick = {
                        runCatching {
                            context.startActivity(Intent(Intent.ACTION_VIEW,
                                Uri.parse("https://www.youtube.com/watch?v=$videoId")))
                        }
                    }) {
                        Text("YouTube", color = androidx.compose.ui.graphics.Color.White)
                    }
                }
            }
        }
    }

    DisposableEffect(videoId) {
        onDispose {
            webView?.apply { stopLoading(); loadUrl("about:blank"); destroy() }
            webView = null
        }
    }
}
@OptIn(UnstableApi::class)
@Composable
internal fun ResolvedMediaPlayer(
    pageUrl: String,
    mediaTitle: String,
    requestHeadersJson: String,
    modifier: Modifier = Modifier,
    thumbnailUrl: String = "",
    autoplayMuted: Boolean = false,
    uploader: String = "",
    platform: String = "",
    recommendationSurface: String = "home",
    onPlaybackStarted: () -> Unit,
    isFullscreen: Boolean = false,
    onToggleFullscreen: () -> Unit = {},
    onMetadata: (String) -> Unit = {}
) {
    val context = LocalContext.current
    var playbackBinder by remember { mutableStateOf<MobsterPlaybackService.LocalBinder?>(null) }
    DisposableEffect(context) {
        val appContext = context.applicationContext
        val connection = object : ServiceConnection {
            override fun onServiceConnected(name: ComponentName, service: IBinder) {
                playbackBinder = service as? MobsterPlaybackService.LocalBinder
            }
            override fun onServiceDisconnected(name: ComponentName) {
                playbackBinder = null
            }
        }
        val serviceIntent = Intent(appContext, MobsterPlaybackService::class.java)
        runCatching { appContext.startService(serviceIntent) }
        val bindIntent = Intent(appContext, MobsterPlaybackService::class.java)
            .setAction(MobsterPlaybackService.ACTION_LOCAL_BIND)
        val bound = runCatching {
            appContext.bindService(bindIntent, connection, Context.BIND_AUTO_CREATE)
        }.getOrDefault(false)
        onDispose {
            if (bound) runCatching { appContext.unbindService(connection) }
            playbackBinder = null
        }
    }
    var resolveAttempt by remember(pageUrl, requestHeadersJson) { mutableStateOf(0) }
    var automaticRefreshAttempted by remember(pageUrl, requestHeadersJson) { mutableStateOf(false) }
    var streamUrl by remember(pageUrl, requestHeadersJson) { mutableStateOf("") }
    var videoTrackUrl by remember(pageUrl, requestHeadersJson) { mutableStateOf("") }
    var audioTrackUrl by remember(pageUrl, requestHeadersJson) { mutableStateOf("") }
    var httpHeaders by remember(pageUrl, requestHeadersJson) { mutableStateOf(emptyMap<String, String>()) }
    var videoHeaders by remember(pageUrl, requestHeadersJson) { mutableStateOf(emptyMap<String, String>()) }
    var audioHeaders by remember(pageUrl, requestHeadersJson) { mutableStateOf(emptyMap<String, String>()) }
    var subtitleConfigurations by remember(pageUrl, requestHeadersJson) {
        mutableStateOf(emptyList<MediaItem.SubtitleConfiguration>())
    }
    var error by remember(pageUrl, requestHeadersJson) { mutableStateOf("") }
    var firstFrameRendered by remember(pageUrl) { mutableStateOf(false) }
    LaunchedEffect(pageUrl, requestHeadersJson, resolveAttempt) {
        streamUrl = ""
        videoTrackUrl = ""
        audioTrackUrl = ""
        httpHeaders = emptyMap()
        videoHeaders = emptyMap()
        audioHeaders = emptyMap()
        subtitleConfigurations = emptyList()
        error = ""
        try {
            // Reuse cookies from Mobster Browser when the user has signed in to
            // a source such as Vimeo. The cookie stays on-device and is passed
            // only to yt-dlp for this exact source URL.
            val resolverHeaders = runCatching {
                val headers = JSONObject(requestHeadersJson.ifBlank { "{}" })
                val cookie = android.webkit.CookieManager.getInstance().getCookie(pageUrl).orEmpty()
                if (cookie.isNotBlank() && !headers.has("Cookie") && !headers.has("cookie")) {
                    headers.put("Cookie", cookie)
                }
                if (!headers.has("Referer") && !headers.has("referer")) headers.put("Referer", pageUrl)
                if (!headers.has("User-Agent") && !headers.has("user-agent")) {
                    headers.put("User-Agent", android.webkit.WebSettings.getDefaultUserAgent(context))
                }
                headers.toString()
            }.getOrDefault(requestHeadersJson)
            val raw = withContext(Dispatchers.IO) {
                ensureVidzapPython(context)
                Python.getInstance().getModule("feed_bridge")
                    .callAttr(
                        "resolve_playback_url", pageUrl,
                        context.applicationInfo.nativeLibraryDir + "/libqjs.so",
                        resolverHeaders
                    ).toString()
            }
            val json = JSONObject(raw)
            if (json.optBoolean("ok")) {
                streamUrl = json.optString("url")
                videoTrackUrl = json.optString("video_url")
                audioTrackUrl = json.optString("audio_url")
                fun readHeaders(key: String): Map<String, String> {
                    val source = json.optJSONObject(key) ?: return emptyMap()
                    val result = linkedMapOf<String, String>()
                    val keys = source.keys()
                    while (keys.hasNext()) {
                        val name = keys.next()
                        val value = source.optString(name)
                        if (value.isNotBlank()) result[name] = value
                    }
                    return result
                }
                httpHeaders = readHeaders("http_headers")
                videoHeaders = readHeaders("video_headers")
                audioHeaders = readHeaders("audio_headers")
                onMetadata(json.optString("description"))
                val subtitleArray = json.optJSONArray("subtitles")
                subtitleConfigurations = buildList {
                    if (subtitleArray != null) for (index in 0 until subtitleArray.length()) {
                        val track = subtitleArray.optJSONObject(index) ?: continue
                        val trackUrl = track.optString("url")
                        val language = track.optString("language")
                        val mime = when (track.optString("ext").lowercase()) {
                            "vtt" -> MimeTypes.TEXT_VTT
                            "srt" -> MimeTypes.APPLICATION_SUBRIP
                            "ttml" -> MimeTypes.APPLICATION_TTML
                            "ass", "ssa" -> MimeTypes.TEXT_SSA
                            else -> null
                        }
                        if ((trackUrl.startsWith("https://") || trackUrl.startsWith("http://")) && mime != null) {
                            val label = track.optString("name").ifBlank { language }
                            add(MediaItem.SubtitleConfiguration.Builder(Uri.parse(trackUrl))
                                .setMimeType(mime)
                                .setLanguage(language)
                                .setLabel(label)
                                .build())
                        }
                    }
                }
            } else {
                error = json.optString("error", "This source did not expose a playable stream.")
                // Never load the source webpage as a substitute for a video stream.
            }
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            throw cancelled
        } catch (e: Exception) {
            android.util.Log.e("MobsterPlayer", "Playback URL resolution failed: $pageUrl", e)
            error = e.message ?: "Could not resolve this video."
            // Keep the failure visible; a webpage is not a playable video.
        }
    }

    val resolved = streamUrl.isNotBlank() || (videoTrackUrl.isNotBlank() && audioTrackUrl.isNotBlank())
    if (!resolved) {
        Box(
            modifier.fillMaxSize().background(androidx.compose.ui.graphics.Color.Black),
            contentAlignment = Alignment.Center
        ) {
            if (thumbnailUrl.isNotBlank()) {
                coil.compose.AsyncImage(
                    model = thumbnailUrl,
                    contentDescription = mediaTitle,
                    modifier = Modifier.fillMaxSize(),
                    contentScale = androidx.compose.ui.layout.ContentScale.Crop
                )
            }
            if (error.isBlank()) {
                androidx.compose.material3.CircularProgressIndicator()
            } else {
                Column(
                    Modifier.fillMaxWidth().padding(MobsterSpacing.md),
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Text(error, color = androidx.compose.ui.graphics.Color.White)
                    Spacer(Modifier.height(12.dp))
                    if (
                        (error.contains("anti-bot verification", ignoreCase = true) ||
                            error.contains("Proof-of-Origin token", ignoreCase = true)) &&
                        (pageUrl.contains("youtube.com", ignoreCase = true) ||
                            pageUrl.contains("youtu.be", ignoreCase = true))
                    ) {
                        OutlinedButton(onClick = {
                            runCatching {
                                context.startActivity(Intent(context, BrowserActivity::class.java).apply {
                                    putExtra(BrowserActivity.EXTRA_START_URL, pageUrl)
                                })
                            }
                        }) {
                            Text("Open in Mobster Browser")
                        }
                        Spacer(Modifier.height(6.dp))
                        OutlinedButton(onClick = {
                            runCatching {
                                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(pageUrl)))
                            }
                        }) {
                            Text("Open original YouTube video")
                        }
                        Spacer(Modifier.height(8.dp))
                    }
                    OutlinedButton(onClick = {
                        error = ""
                        resolveAttempt += 1
                    }) {
                        Text("Retry video extraction")
                    }
                }
            }
        }
    } else {
        val player = playbackBinder?.player
        if (player == null) {
            Box(modifier, contentAlignment = Alignment.Center) {
                androidx.compose.material3.CircularProgressIndicator()
            }
        } else {
        LaunchedEffect(player) {
            val audioOnlyPreference = context.getSharedPreferences("mobster_playback_state", 0)
                .getBoolean("audio_only", false)
            player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, audioOnlyPreference).build()
            playbackBinder?.setAudioOnly(audioOnlyPreference)
            var lastRecordedSecond = 0L
            while (true) {
                if (player.isPlaying) {
                    val second = player.currentPosition / 1000L
                    if (second >= lastRecordedSecond + 5L) {
                        FeedEngagement.record(context, "watch_duration", pageUrl, mediaTitle,
                            uploader, platform, value = second,
                            duration = (player.duration / 1000L).coerceAtLeast(0L),
                            surface = recommendationSurface)
                        lastRecordedSecond = second
                    }
                }
                delay(1000)
            }
        }
        var playerFailure by remember(pageUrl) { mutableStateOf("") }
        DisposableEffect(player, streamUrl, videoTrackUrl, audioTrackUrl, resolveAttempt) {
            val listener = object : Player.Listener {
                override fun onRenderedFirstFrame() {
                    firstFrameRendered = true
                }
                override fun onIsPlayingChanged(isPlaying: Boolean) {
                    if (isPlaying) onPlaybackStarted()
                }
                override fun onPlaybackStateChanged(playbackState: Int) {
                    if (playbackState == Player.STATE_ENDED) {
                        FeedEngagement.record(context, "watch_complete", pageUrl, mediaTitle,
                            uploader, platform, value = (player.duration / 1000L).coerceAtLeast(0L),
                            duration = (player.duration / 1000L).coerceAtLeast(0L),
                            surface = recommendationSurface)
                    }
                }
                override fun onPlayerError(playbackError: androidx.media3.common.PlaybackException) {
                    android.util.Log.e("MobsterPlayer", "Media3 playback failed: $pageUrl", playbackError)
                    firstFrameRendered = false
                    val causes = generateSequence(playbackError as Throwable?) { it.cause }
                        .take(12).toList()
                    val recoverableNetworkFailure = causes.any { cause ->
                        val name = cause.javaClass.simpleName
                        name.contains("HttpDataSource", ignoreCase = true) ||
                            name.contains("InvalidResponseCode", ignoreCase = true) ||
                            name in setOf("UnknownHostException", "SocketTimeoutException",
                                "ConnectException", "NoRouteToHostException")
                    }
                    if (recoverableNetworkFailure && !automaticRefreshAttempted) {
                        // Signed media URLs and CDN tokens can expire while a feed
                        // card remains open. Re-resolve the original page URL once;
                        // never loop endlessly on a genuinely unsupported stream.
                        automaticRefreshAttempted = true
                        playerFailure = ""
                        error = "Refreshing the stream…"
                        streamUrl = ""
                        videoTrackUrl = ""
                        audioTrackUrl = ""
                        resolveAttempt += 1
                    } else {
                        playerFailure = playbackError.message ?: "This video format is not supported."
                        streamUrl = ""
                        videoTrackUrl = ""
                        audioTrackUrl = ""
                        error = playerFailure
                    }
                }
            }
            player.addListener(listener)
            fun mediaSourceFactory(headers: Map<String, String>): DefaultMediaSourceFactory =
                MediaPlaybackCache.mediaSourceFactory(context, headers)
            try {
                if (videoTrackUrl.isNotBlank() && audioTrackUrl.isNotBlank()) {
                    val videoFactory = mediaSourceFactory(videoHeaders)
                    val audioFactory = mediaSourceFactory(audioHeaders)
                    val videoItem = MediaItem.Builder().setUri(videoTrackUrl)
                        .setMediaMetadata(androidx.media3.common.MediaMetadata.Builder().setTitle(mediaTitle).setDisplayTitle(mediaTitle).build())
                        .setSubtitleConfigurations(subtitleConfigurations).build()
                    val videoSource = videoFactory.createMediaSource(videoItem)
                    val audioSource = audioFactory.createMediaSource(MediaItem.fromUri(audioTrackUrl))
                    val restoreDescriptor = JSONObject()
                        .put("page_url", pageUrl)
                        .put("video_url", videoTrackUrl).put("audio_url", audioTrackUrl)
                        .put("video_headers", JSONObject(videoHeaders))
                        .put("audio_headers", JSONObject(audioHeaders)).toString()
                    playbackBinder?.play(
                        MergingMediaSource(true, videoSource, audioSource),
                        pageUrl,
                        restoreDescriptor
                    )
                } else {
                    val factory = mediaSourceFactory(httpHeaders)
                    val item = MediaItem.Builder().setUri(streamUrl)
                        .setMediaMetadata(androidx.media3.common.MediaMetadata.Builder().setTitle(mediaTitle).setDisplayTitle(mediaTitle).build())
                        .setSubtitleConfigurations(subtitleConfigurations).build()
                    val restoreDescriptor = JSONObject()
                        .put("page_url", pageUrl)
                        .put("stream_url", streamUrl).put("headers", JSONObject(httpHeaders)).toString()
                    playbackBinder?.play(factory.createMediaSource(item), pageUrl, restoreDescriptor)
                }
            } catch (playbackError: Exception) {
                android.util.Log.e("MobsterPlayer", "Could not prepare media source: $pageUrl", playbackError)
                playerFailure = playbackError.message ?: "This video could not be prepared."
            }
            onDispose {
                player.removeListener(listener)
                // The service owns the player; keep it alive for background playback.
            }
        }
        if (playerFailure.isNotBlank()) {
            Box(modifier, contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(playerFailure, Modifier.padding(18.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
                    TextButton(onClick = {
                        playerFailure = ""
                        resolveAttempt += 1
                    }) { Text("Retry playback") }
                }
            }
        } else {
            var controlsLocked by remember(pageUrl) { mutableStateOf(false) }
            var speedMenuExpanded by remember { mutableStateOf(false) }
            var moreMenuExpanded by remember { mutableStateOf(false) }
            var audioOnly by remember(pageUrl) {
                mutableStateOf(context.getSharedPreferences("mobster_playback_state", 0)
                    .getBoolean("audio_only", false))
            }
            var gestureMessage by remember { mutableStateOf("") }
            var currentPosition by remember(player) { mutableStateOf(player.currentPosition.coerceAtLeast(0L)) }
            var totalDuration by remember(player) { mutableStateOf(player.duration.takeIf { it > 0L } ?: 0L) }
            var isPlaying by remember(player) { mutableStateOf(player.isPlaying) }
            var muted by remember(pageUrl) { mutableStateOf(autoplayMuted) }
            LaunchedEffect(player, pageUrl, autoplayMuted) {
                muted = autoplayMuted
                player.volume = if (autoplayMuted) 0f else 1f
            }
            LaunchedEffect(player) {
                while (true) {
                    currentPosition = player.currentPosition.coerceAtLeast(0L)
                    totalDuration = player.duration.takeIf { it > 0L } ?: 0L
                    isPlaying = player.isPlaying
                    delay(250)
                }
            }
            LaunchedEffect(gestureMessage) {
                if (gestureMessage.isNotBlank()) {
                    delay(1_100)
                    gestureMessage = ""
                }
            }
            Box(modifier) {
                AndroidView(
                    modifier = Modifier.fillMaxSize()
                        .pointerInput(player, controlsLocked) {
                            var startX = 0f
                            var totalX = 0f
                            var totalY = 0f
                            var startVolume = 0
                            var startBrightness = 0.5f
                            detectDragGestures(
                                onDragStart = { point ->
                                    startX = point.x
                                    totalX = 0f
                                    totalY = 0f
                                    val audio = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
                                    startVolume = audio.getStreamVolume(AudioManager.STREAM_MUSIC)
                                    startBrightness = (context as? Activity)?.window?.attributes?.screenBrightness
                                        ?.takeIf { it >= 0f } ?: 0.5f
                                },
                                onDragEnd = {
                                    if (!controlsLocked && abs(totalX) > abs(totalY) && abs(totalX) > 24f) {
                                        val delta = (totalX / size.width * 120_000L).toLong()
                                        player.seekTo((player.currentPosition + delta).coerceAtLeast(0L))
                                        gestureMessage = if (delta >= 0) "Seek forward" else "Seek backward"
                                    }
                                },
                                onDragCancel = {},
                                onDrag = { change, amount ->
                                    if (!controlsLocked) {
                                        totalX += amount.x
                                        totalY += amount.y
                                        if (abs(totalY) > 12f && abs(totalY) > abs(totalX)) {
                                            if (startX < size.width / 2f) {
                                                val next = (startBrightness - totalY / size.height).coerceIn(0.02f, 1f)
                                                (context as? Activity)?.window?.let { window ->
                                                    val attrs = window.attributes
                                                    attrs.screenBrightness = next
                                                    window.attributes = attrs
                                                }
                                                gestureMessage = "Brightness ${(next * 100).roundToInt()}%"
                                            } else {
                                                val audio = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
                                                val maxVolume = audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1)
                                                val next = (startVolume - (totalY / size.height * maxVolume))
                                                    .roundToInt().coerceIn(0, maxVolume)
                                                audio.setStreamVolume(AudioManager.STREAM_MUSIC, next, 0)
                                                gestureMessage = "Volume ${next * 100 / maxVolume}%"
                                            }
                                        }
                                        change.consume()
                                    }
                                }
                            )
                        },
                    factory = { ctx -> PlayerView(ctx).apply {
                        this.player = player
                        useController = false
                        setShutterBackgroundColor(android.graphics.Color.BLACK)
                        setBackgroundColor(android.graphics.Color.BLACK)
                        setKeepContentOnPlayerReset(true)
                        resizeMode = androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_FIT
                    } },
                    update = {
                        it.player = player
                        it.useController = false
                    }
                )

                // Keep the poster visible until the first decoded frame arrives.
                if (!firstFrameRendered && thumbnailUrl.isNotBlank()) {
                    coil.compose.AsyncImage(
                        model = thumbnailUrl,
                        contentDescription = mediaTitle,
                        modifier = Modifier.fillMaxSize(),
                        contentScale = androidx.compose.ui.layout.ContentScale.Crop
                    )
                }

                // Double-tap hit area stays clear of the bottom controls. It is a
                // transparent Compose layer, so the native PlayerView cannot swallow it.
                if (!controlsLocked) {
                    Box(
                        Modifier.align(Alignment.TopCenter).fillMaxWidth().fillMaxHeight(.78f)
                            .pointerInput(player) {
                                detectTapGestures(onDoubleTap = { point ->
                                    val forward = point.x >= size.width / 2f
                                    val target = if (forward) player.currentPosition + 10_000L
                                        else (player.currentPosition - 10_000L).coerceAtLeast(0L)
                                    player.seekTo(target)
                                    currentPosition = target
                                    gestureMessage = if (forward) "+10 sec" else "−10 sec"
                                })
                            }
                    )
                }

                if (gestureMessage.isNotBlank()) {
                    Text(
                        gestureMessage,
                        Modifier.align(Alignment.Center).padding(MobsterSpacing.md),
                        color = androidx.compose.ui.graphics.Color.White,
                        style = MaterialTheme.typography.titleMedium
                    )
                }

                if (!controlsLocked) {
                    Column(
                        Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.sm)
                    ) {
                        Slider(
                            value = if (totalDuration > 0L) currentPosition.coerceIn(0L, totalDuration).toFloat() else 0f,
                            onValueChange = { currentPosition = it.toLong(); player.seekTo(it.toLong()) },
                            valueRange = 0f..(totalDuration.coerceAtLeast(1L).toFloat())
                        )
                        Row(
                            Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween
                        ) {
                            Text(
                                "${formatPlayerTime(currentPosition)} / ${formatPlayerTime(totalDuration)}",
                                color = androidx.compose.ui.graphics.Color.White,
                                style = MaterialTheme.typography.labelSmall
                            )
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                IconButton(onClick = {
                                    muted = !muted
                                    player.volume = if (muted) 0f else 1f
                                }) {
                                    Icon(if (muted) Icons.Outlined.VolumeOff else Icons.Outlined.VolumeUp,
                                        contentDescription = if (muted) "Unmute" else "Mute",
                                        tint = androidx.compose.ui.graphics.Color.White)
                                }
                                IconButton(onClick = {
                                    showSafeTrackSelectionDialog(context, player, C.TRACK_TYPE_TEXT, "Subtitles") {
                                        gestureMessage = it
                                    }
                                }) {
                                    Icon(Icons.Outlined.ClosedCaption, contentDescription = "Captions",
                                        tint = androidx.compose.ui.graphics.Color.White)
                                }
                                TextButton(onClick = {
                                    player.seekTo((player.currentPosition - 10_000L).coerceAtLeast(0L))
                                }) { Text("−10", color = androidx.compose.ui.graphics.Color.White) }
                                TextButton(onClick = {
                                    if (player.isPlaying) player.pause() else player.play()
                                }) {
                                    Text(if (isPlaying) "Ⅱ" else "▶", color = androidx.compose.ui.graphics.Color.White,
                                        style = MaterialTheme.typography.titleLarge)
                                }
                                TextButton(onClick = {
                                    val end = totalDuration.takeIf { it > 0L } ?: Long.MAX_VALUE
                                    player.seekTo((player.currentPosition + 10_000L).coerceAtMost(end))
                                }) { Text("+10", color = androidx.compose.ui.graphics.Color.White) }
                                IconButton(onClick = onToggleFullscreen) {
                                    Icon(if (isFullscreen) Icons.Outlined.FullscreenExit else Icons.Outlined.Fullscreen,
                                        contentDescription = if (isFullscreen) "Exit fullscreen" else "Enter fullscreen",
                                        tint = androidx.compose.ui.graphics.Color.White)
                                }
                            }
                        }
                        Row(
                            Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween
                        ) {
                            TextButton(onClick = { speedMenuExpanded = true }) {
                                Text("${player.playbackParameters.speed}×", color = androidx.compose.ui.graphics.Color.White)
                            }
                            Box {
                                TextButton(onClick = { moreMenuExpanded = true }) {
                                    Text("⋯", color = androidx.compose.ui.graphics.Color.White,
                                        style = MaterialTheme.typography.headlineSmall)
                                }
                                DropdownMenu(
                                    expanded = moreMenuExpanded,
                                    onDismissRequest = { moreMenuExpanded = false }
                                ) {
                                    DropdownMenuItem(text = { Text("Subtitles") }, onClick = {
                                        moreMenuExpanded = false
                                        showSafeTrackSelectionDialog(context, player, C.TRACK_TYPE_TEXT, "Subtitles") {
                                            gestureMessage = it
                                        }
                                    })
                                    DropdownMenuItem(text = { Text("Video quality") }, onClick = {
                                        moreMenuExpanded = false
                                        showSafeTrackSelectionDialog(context, player, C.TRACK_TYPE_VIDEO, "Video quality") {
                                            gestureMessage = it
                                        }
                                    })
                                    DropdownMenuItem(text = { Text("Audio track") }, onClick = {
                                        moreMenuExpanded = false
                                        showSafeTrackSelectionDialog(context, player, C.TRACK_TYPE_AUDIO, "Audio track") {
                                            gestureMessage = it
                                        }
                                    })
                                    DropdownMenuItem(text = { Text(if (audioOnly) "Show video" else "Audio only") }, onClick = {
                                        audioOnly = !audioOnly
                                        player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                                            .setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, audioOnly).build()
                                        context.getSharedPreferences("mobster_playback_state", 0).edit()
                                            .putBoolean("audio_only", audioOnly).apply()
                                        playbackBinder?.setAudioOnly(audioOnly)
                                        moreMenuExpanded = false
                                    })
                                    DropdownMenuItem(text = { Text("Picture in picture") }, onClick = {
                                        moreMenuExpanded = false
                                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                                            (context as? Activity)?.enterPictureInPictureMode(
                                                PictureInPictureParams.Builder().setAspectRatio(Rational(16, 9)).build()
                                            )
                                        }
                                    })
                                    DropdownMenuItem(text = { Text("Lock controls") }, onClick = {
                                        moreMenuExpanded = false
                                        controlsLocked = true
                                    })
                                }
                                DropdownMenu(
                                    expanded = speedMenuExpanded,
                                    onDismissRequest = { speedMenuExpanded = false }
                                ) {
                                    listOf(0.5f, 0.75f, 1f, 1.25f, 1.5f, 1.75f, 2f).forEach { rate ->
                                        DropdownMenuItem(text = { Text("${rate}×") }, onClick = {
                                            player.setPlaybackSpeed(rate)
                                            context.getSharedPreferences("mobster_playback_state", 0).edit()
                                                .putFloat("playback_speed", rate).apply()
                                            speedMenuExpanded = false
                                        })
                                    }
                                }
                            }
                        }
                    }
                } else {
                    TextButton(
                        onClick = { controlsLocked = false },
                        modifier = Modifier.align(Alignment.TopEnd).padding(8.dp)
                    ) { Text("Unlock", color = androidx.compose.ui.graphics.Color.White) }
                }
            }
        }
        }
    }
}

private fun formatPlayerTime(milliseconds: Long): String {
    val totalSeconds = (milliseconds.coerceAtLeast(0L) / 1000L)
    val hours = totalSeconds / 3600L
    val minutes = (totalSeconds % 3600L) / 60L
    val seconds = totalSeconds % 60L
    return if (hours > 0L) "%d:%02d:%02d".format(hours, minutes, seconds)
    else "%d:%02d".format(minutes, seconds)
}

private fun showSafeTrackSelectionDialog(
    context: Context,
    player: Player,
    trackType: Int,
    title: String,
    onUnavailable: (String) -> Unit
) {
    val available = player.currentTracks.groups.any { group ->
        group.type == trackType && group.isSupported && group.length > 0
    }
    if (!available) {
        onUnavailable(
            when (trackType) {
                C.TRACK_TYPE_TEXT -> "No subtitles available"
                C.TRACK_TYPE_VIDEO -> "No alternate quality available"
                else -> "No alternate audio tracks available"
            }
        )
        return
    }
    runCatching {
        TrackSelectionDialogBuilder(context, title, player, trackType).build().show()
    }.onFailure { error ->
        android.util.Log.e("MobsterPlayer", "Could not open $title selector", error)
        onUnavailable("Couldn't open $title options")
    }
}

private fun titleForMedia(value: String): String =
    runCatching { Uri.parse(value).host.orEmpty() }.getOrDefault("").ifBlank { "Mobster video" }

private fun isValidPlayerUrl(value: String): Boolean {
    val uri = runCatching { Uri.parse(value) }.getOrNull() ?: return false
    return (uri.scheme.equals("https", true) || uri.scheme.equals("http", true)) && !uri.host.isNullOrBlank()
}
