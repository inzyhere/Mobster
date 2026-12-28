package com.inzyhere.universalvideoextractor

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.core.view.doOnLayout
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
import kotlinx.coroutines.delay

/** Only validated public YouTube video identities use the official playback surface.
 * Catalogue identity, native files and all other providers retain their own routes. */
internal fun officialYouTubeId(url: String, contentContext: CatalogContentContext? = null): String? =
    if (contentContext != null) null else MobsterYouTubeEmbedContract.videoId(url)


private fun android.graphics.Rect.toLongArea(): Long = width().toLong() * height().toLong()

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

/** Stable composition identity for the resizeable Watch provider surface. The
 * caller owns the visibility/bounds policy; only a new identity or an unsafe
 * window/covers-player state should dispose this foreground slot. */
@Composable
internal fun MobsterWatchProviderSlot(
    videoId: String,
    mount: Boolean,
    player: @Composable () -> Unit,
    poster: @Composable () -> Unit
) {
    androidx.compose.runtime.key(videoId) {
        if (mount) player() else poster()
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
    fullscreenEnabled: Boolean = false,
    initialPositionMs: Long = 0L,
    onPlaybackStarted: () -> Unit = {},
    onPlayingChanged: (Boolean) -> Unit = {},
    onEnded: () -> Unit = {},
    onProgress: (Long, Long) -> Unit = { _, _ -> },
    onFullscreenStarting: () -> Unit = {}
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
    val latestFullscreenStarting by rememberUpdatedState(onFullscreenStarting)
    val key = remember(videoId) { LocalPlaybackProgressStore.key("https://www.youtube.com/watch?v=$videoId", null) }
    var previouslyStarted by remember(videoId) { mutableStateOf(false) }
    var error by remember(videoId) { mutableStateOf<Int?>(null) }
    var attempt by remember(videoId) { mutableIntStateOf(0) }
    BoxWithConstraints(modifier.background(Color.Black), contentAlignment = Alignment.Center) {
        if (!active || !resumed || !MobsterYouTubeEmbedContract.canMount(maxWidth.value, maxHeight.value)) {
            // Do not keep an invisible or undersized embed playing.
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text("Open video to play", color = Color.White)
                if (active && resumed) TextButton(onClick = { openOriginalYouTube(context, videoId) }) {
                    Text("Open in YouTube")
                }
            }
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
            var rendererGone by remember { mutableStateOf(false) }
            var ready by remember { mutableStateOf(false) }
            val activity = audioHostActivity(context)
            val fullscreenHost = remember(activity) {
                activity?.let { MobsterProviderFullscreen(it) }
            }
            BackHandler(enabled = fullscreenHost?.showing == true) { fullscreenHost?.hide() }
            LaunchedEffect(ready) {
                if (!ready && WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
                    delay(20_000)
                    if (validView && !ready) error = -2
                }
            }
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
                    fullscreenHost?.hide()
                    checkpoint()
                    latestPlaying(false)
                }
            }
            AndroidView(
                modifier = Modifier.fillMaxSize(),
                factory = { host ->
                    val container = FrameLayout(host)
                    val web = WebView(host).apply {
                        layoutParams = ViewGroup.LayoutParams(
                            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                        // Leave rendering on the window's hardware-accelerated compositor.
                        // No software bitmap or forced offscreen layer for video.
                        setLayerType(View.LAYER_TYPE_NONE, null)
                        setBackgroundColor(android.graphics.Color.BLACK)
                        webChromeClient = object : WebChromeClient() {
                            override fun onShowCustomView(view: View, callback: WebChromeClient.CustomViewCallback) {
                                if (!fullscreenEnabled || !validView || !latestActive ||
                                    fullscreenHost?.show(view, callback) { latestFullscreenStarting() } != true) callback.onCustomViewHidden()
                            }
                            override fun onHideCustomView() { fullscreenHost?.hide() }
                        }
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
                            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                                rendererGone = true
                                fullscreenHost?.hide()
                                container.removeView(view)
                                view.destroy()
                                if (validView) error = -3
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
                                        "ready" -> ready = true
                                        "progress" -> {
                                            val values = event.optJSONArray("value")
                                            val p = values?.optDouble(0, -1.0) ?: -1.0
                                            val d = values?.optDouble(1, -1.0) ?: -1.0
                                            val sameVideo = MobsterYouTubeEmbedContract.videoId(values?.optString(2).orEmpty()) == videoId
                                            if (sameVideo && p.isFinite() && d.isFinite() && p >= 0 && d > 0 && d <= 604800.0 && p <= d + 2) {
                                                position = (p * 1000).toLong()
                                                duration = (d * 1000).toLong()
                                                if (started) latestProgress(position, duration)
                                                checkpoint()
                                            }
                                        }
                                        "state" -> {
                                            ready = true
                                            val values = event.optJSONArray("value")
                                            val state = values?.optInt(0, -1) ?: -1
                                            val sameVideo = MobsterYouTubeEmbedContract.videoId(values?.optString(1).orEmpty()) == videoId
                                            latestPlaying(state == 1 && sameVideo)
                                            if (!sameVideo) return@addWebMessageListener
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
                        // Start after the native view has real bounds instead of creating an
                        // iframe against a zero-size transient Compose layout.
                        doOnLayout {
                            val visible = android.graphics.Rect()
                            val mostlyVisible = getGlobalVisibleRect(visible) &&
                                visible.toLongArea() * 2L > width.toLong() * height
                            if (validView && latestActive && isShown && isHardwareAccelerated &&
                                width > 0 && height > 0 && mostlyVisible) {
                                loadDataWithBaseURL("$origin/", MobsterYouTubeEmbedContract.html(
                                    videoId, origin, resumeMs, autoplay, muted, fullscreenEnabled),
                                    "text/html", "UTF-8", null)
                            } else if (validView && latestActive) error = -2
                        }
                    }
                    container.addView(web, FrameLayout.LayoutParams(-1, -1))
                    container
                },
                onRelease = { container ->
                    fullscreenHost?.hide()
                    val web = container.getChildAt(0) as? WebView
                    if (web != null && !rendererGone) {
                        runCatching { web.stopLoading(); web.onPause() }
                        container.removeView(web)
                        runCatching { web.destroy() }
                    }
                }
            )
        }
    }
}


/** The provider's actual fullscreen custom View, not Mobster lookalike controls.
 * Remove it and restore the portrait window on Back, provider exit or disposal. */
private class MobsterProviderFullscreen(private val activity: android.app.Activity) {
    private val window = MobsterWatchWindow(activity)
    private var container: FrameLayout? = null
    private var callback: WebChromeClient.CustomViewCallback? = null
    var showing by mutableStateOf(false)
        private set

    fun show(view: View, exit: WebChromeClient.CustomViewCallback, beforeRotation: () -> Unit): Boolean {
        if (showing || activity.isFinishing || activity.isDestroyed || view.parent != null) return false
        val root = activity.findViewById<ViewGroup>(android.R.id.content) ?: return false
        val frame = FrameLayout(activity).apply {
            setBackgroundColor(android.graphics.Color.BLACK)
            addView(view, FrameLayout.LayoutParams(-1, -1))
        }
        container = frame
        callback = exit
        root.addView(frame, ViewGroup.LayoutParams(-1, -1))
        showing = true
        beforeRotation()
        window.update(true)
        return true
    }

    fun hide() {
        val frame = container ?: return
        val exit = callback
        container = null
        callback = null
        showing = false
        (frame.parent as? ViewGroup)?.removeView(frame)
        frame.removeAllViews()
        window.update(false)
        window.release()
        runCatching { exit?.onCustomViewHidden() }
    }
}
