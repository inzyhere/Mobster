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
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.weight
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.unit.dp
import androidx.media3.common.MediaItem
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView

class VideoPlayerActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val url = intent.getStringExtra(EXTRA_PLAYER_URL).orEmpty()
        val title = intent.getStringExtra(EXTRA_PLAYER_TITLE).orEmpty().ifBlank { "Now playing" }
        if (!isValidPlayerUrl(url)) {
            finish()
            return
        }
        val youtubeId = youtubeVideoId(url)
        setContent {
            val dark = getSharedPreferences("vidzap_settings", 0).getBoolean("dark_mode", false)
            VidzapTheme(dark) {
                PlayerScreen(
                    url = url,
                    title = title,
                    youtubeId = youtubeId,
                    onBack = { finish() },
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
    }
}

private fun youtubeVideoId(raw: String): String? {
    val uri = runCatching { Uri.parse(raw) }.getOrNull() ?: return null
    val host = uri.host?.lowercase().orEmpty()
    return when {
        host == "youtu.be" -> uri.lastPathSegment
        host.endsWith("youtube.com") && uri.path == "/watch" -> uri.getQueryParameter("v")
        host.endsWith("youtube.com") && uri.path?.startsWith("/shorts/") == true ->
            uri.pathSegments.getOrNull(1)
        host.endsWith("youtube.com") && uri.path?.startsWith("/embed/") == true ->
            uri.pathSegments.getOrNull(1)
        else -> null
    }?.takeIf { it.matches(Regex("[A-Za-z0-9_-]{6,20}")) }
}

@Composable
private fun PlayerScreen(
    url: String,
    title: String,
    youtubeId: String?,
    onBack: () -> Unit,
    onDownload: () -> Unit
) {
    Column(Modifier.fillMaxSize()) {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            IconButton(onClick = onBack) { Icon(Icons.Outlined.ArrowBack, contentDescription = "Back") }
            Text(title, Modifier.weight(1f), style = MaterialTheme.typography.titleMedium, maxLines = 2)
        }
        if (youtubeId != null) {
            YouTubeEmbed(youtubeId, Modifier.fillMaxWidth().height(230.dp))
        } else {
            DirectMediaPlayer(url, Modifier.fillMaxWidth().height(230.dp))
        }
        Column(
            Modifier.weight(1f).fillMaxWidth().padding(18.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Text(if (youtubeId != null) "Playing with the official YouTube embedded player"
                else "Playing a directly accessible media URL",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text("Download availability depends on the source and its access rules.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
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
private fun YouTubeEmbed(videoId: String, modifier: Modifier = Modifier) {
    AndroidView(
        modifier = modifier,
        factory = { context ->
            WebView(context).apply {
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
                    <!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1"></head>
                    <body style="margin:0;background:#000">
                    <iframe width="100%" height="100%" style="position:absolute;inset:0;border:0"
                    src="https://www.youtube-nocookie.com/embed/$videoId?playsinline=1&rel=0"
                    title="YouTube video player" frameborder="0"
                    allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
                    referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe>
                    </body></html>
                """.trimIndent()
                loadDataWithBaseURL("https://www.youtube-nocookie.com", html, "text/html", "UTF-8", null)
            }
        },
        update = { }
    )
}

@Composable
private fun DirectMediaPlayer(url: String, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val player = remember(url) {
        ExoPlayer.Builder(context).build().apply {
            setMediaItem(MediaItem.fromUri(url))
            prepare()
            playWhenReady = false
        }
    }
    DisposableEffect(player) { onDispose { player.release() } }
    AndroidView(
        modifier = modifier,
        factory = { ctx -> PlayerView(ctx).apply { this.player = player } },
        update = { it.player = player }
    )
}

private fun isValidPlayerUrl(value: String): Boolean {
    val uri = runCatching { Uri.parse(value) }.getOrNull() ?: return false
    return (uri.scheme.equals("https", true) || uri.scheme.equals("http", true)) && !uri.host.isNullOrBlank()
}
