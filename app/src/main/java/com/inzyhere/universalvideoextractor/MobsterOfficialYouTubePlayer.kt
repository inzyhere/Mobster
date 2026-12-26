package com.inzyhere.universalvideoextractor

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import org.json.JSONObject

/** Only validated public YouTube video identities use the official playback surface.
 * Catalogue identity, native files and all other providers retain their own routes. */
internal fun officialYouTubeId(url: String, contentContext: CatalogContentContext? = null): String? {
    if (contentContext != null) return null
    val uri = runCatching { java.net.URI(url) }.getOrNull() ?: return null
    val scheme = uri.scheme?.lowercase(java.util.Locale.ROOT)
    if (scheme !in setOf("http", "https") || uri.userInfo != null ||
        uri.host.isNullOrBlank() || (uri.port != -1 && uri.port != if (scheme == "https") 443 else 80)) return null
    return MobsterPlaybackRouter.youtubeVideoId(url)?.takeIf { it.matches(Regex("[A-Za-z0-9_-]{11}")) }
}


private fun openYouTubeLink(context: Context, uri: Uri) {
    if (uri.scheme != "https" || uri.userInfo != null || uri.port !in setOf(-1, 443) ||
        uri.host?.lowercase() !in setOf("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "support.google.com")) return
    runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, uri).setPackage("com.google.android.youtube")) }
        .recoverCatching { context.startActivity(Intent(Intent.ACTION_VIEW, uri)) }
}
private fun openOriginalYouTube(context: Context, videoId: String) {
    if (videoId.matches(Regex("[A-Za-z0-9_-]{11}"))) {
        openYouTubeLink(context, Uri.parse("https://www.youtube.com/watch?v=$videoId"))
    }
}

/** An in-app player, not a source webpage or a direct-stream extraction fallback.
 * Mount only while visible/resumed; destroy on dismissal to stop provider audio.
 * The bridge is restricted to the app-origin main frame, not third-party frames. */
@SuppressLint("SetJavaScriptEnabled")
@Composable
internal fun MobsterOfficialYouTubePlayer(
    videoId: String,
    modifier: Modifier = Modifier,
    active: Boolean,
    autoplay: Boolean = true,
    muted: Boolean = false,
    initialPositionMs: Long = 0L,
    onPlaybackStarted: () -> Unit = {},
    onPlayingChanged: (Boolean) -> Unit = {},
    onEnded: () -> Unit = {},
    onProgress: (Long, Long) -> Unit = { _, _ -> }
) {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    var resumed by remember(lifecycle) { mutableStateOf(lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) }
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, _ ->
            resumed = lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    val latestStarted by rememberUpdatedState(onPlaybackStarted)
    val latestPlaying by rememberUpdatedState(onPlayingChanged)
    val latestEnded by rememberUpdatedState(onEnded)
    val latestProgress by rememberUpdatedState(onProgress)
    val latestActive by rememberUpdatedState(active && resumed)
    val key = remember(videoId) { LocalPlaybackProgressStore.key("https://www.youtube.com/watch?v=$videoId", null) }
    var previouslyStarted by remember(videoId) { mutableStateOf(false) }
    var error by remember(videoId) { mutableStateOf<Int?>(null) }
    var attempt by remember(videoId) { mutableIntStateOf(0) }
    BoxWithConstraints(modifier.background(Color.Black), contentAlignment = Alignment.Center) {
        if (!active || !resumed || maxWidth < 200.dp || maxHeight < 200.dp) {
            // Do not keep an invisible or undersized embed playing.
            Text("Open video to play", color = Color.White)
            return@BoxWithConstraints
        }
        if (error != null) {
            Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.padding(12.dp)) {
                Text(MobsterYouTubeEmbedContract.errorMessage(error!!), color = Color.White)
                TextButton(onClick = { error = null; attempt++ }) { Text("Retry") }
                TextButton(onClick = { openOriginalYouTube(context, videoId) }) { Text("Open in YouTube") }
            }
            return@BoxWithConstraints
        }
        androidx.compose.runtime.key(videoId, attempt) {
            var validView by remember { mutableStateOf(true) }
            var started by remember { mutableStateOf(false) }
            var position by remember { mutableLongStateOf(0L) }
            var duration by remember { mutableLongStateOf(0L) }
            var completed by remember { mutableStateOf(false) }
            val origin = remember(context.packageName) { MobsterYouTubeEmbedContract.origin(context.packageName) }
            val resumeMs = remember(videoId, attempt) {
                initialPositionMs.takeIf { it > 0L && !previouslyStarted } ?:
                    LocalPlaybackProgressStore.get(context, key)?.resumePositionMs() ?: 0L
            }
            fun checkpoint() {
                if (started && duration > 0L) LocalPlaybackProgressStore.save(context, key, position, duration, completed)
            }
            DisposableEffect(Unit) {
                onDispose {
                    validView = false
                    checkpoint()
                    latestPlaying(false)
                }
            }
            AndroidView(
                modifier = Modifier.fillMaxSize(),
                factory = { host ->
                    WebView(host).apply {
                        setBackgroundColor(android.graphics.Color.BLACK)
                        settings.javaScriptEnabled = true
                        settings.domStorageEnabled = true
                        settings.allowFileAccess = false
                        settings.allowContentAccess = false
                        settings.javaScriptCanOpenWindowsAutomatically = false
                        settings.setSupportMultipleWindows(false)
                        settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                        settings.mediaPlaybackRequiresUserGesture = !autoplay
                        webViewClient = object : WebViewClient() {
                            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                                if (!request.isForMainFrame) return false
                                // No arbitrary top-level navigation; the original is an explicit user action.
                                if (request.hasGesture()) openYouTubeLink(host, request.url)
                                return true
                            }
                            override fun onReceivedError(view: WebView, request: WebResourceRequest, failure: WebResourceError) {
                                if (request.isForMainFrame && validView && latestActive) error = -1
                            }
                        }
                        if (WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
                            WebViewCompat.addWebMessageListener(this, "MobsterPlayerEvents", setOf(origin)) {
                                    _, message, sourceOrigin, isMainFrame, _ ->
                                if (validView && latestActive && isMainFrame &&
                                    sourceOrigin.toString().trimEnd('/') == origin) {
                                    val event = runCatching { JSONObject(message.data.orEmpty()) }.getOrNull()
                                    when (event?.optString("type")) {
                                        "progress" -> {
                                            val values = event.optJSONArray("value")
                                            val p = values?.optDouble(0, -1.0) ?: -1.0
                                            val d = values?.optDouble(1, -1.0) ?: -1.0
                                            if (p.isFinite() && d.isFinite() && p >= 0 && d > 0 && d <= 604800.0 && p <= d + 2) {
                                                position = (p * 1000).toLong()
                                                duration = (d * 1000).toLong()
                                                if (started) latestProgress(position, duration)
                                                checkpoint()
                                            }
                                        }
                                        "state" -> {
                                            val state = event.optInt("value", -1)
                                            latestPlaying(state == 1)
                                            if (state == 1) {
                                                completed = false
                                                if (!started) { started = true; previouslyStarted = true; latestStarted() }
                                            }
                                            if (state == 2 || state == 0) {
                                                if (state == 0 && started) completed = true
                                                checkpoint()
                                                if (state == 0 && started) latestEnded()
                                            }
                                        }
                                        "error" -> error = event.optInt("value", -1)
                                    }
                                }
                            }
                        }
                        // Correct app identity / Referer; never impersonate youtube.com.
                        loadDataWithBaseURL(origin, MobsterYouTubeEmbedContract.html(
                            videoId, origin, resumeMs, autoplay, muted), "text/html", "UTF-8", null)
                    }
                },
                onRelease = { view ->
                    runCatching { view.stopLoading(); view.loadUrl("about:blank"); view.destroy() }
                }
            )
        }
    }
}
