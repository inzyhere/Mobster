package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.view.ViewGroup
import androidx.activity.ComponentActivity
import androidx.compose.runtime.*
import androidx.compose.ui.platform.ComposeView
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import java.lang.ref.WeakReference

/** Only the foreground host owns the watch overlay. Media stays in the service. */
internal object VideoPresentation {
    private var surface = WeakReference<ComposeView>(null)
    var active by mutableStateOf(false)
        private set

    fun close() {
        val view = surface.get()
        surface.clear()
        active = false
        (view?.parent as? ViewGroup)?.removeView(view)
    }

    fun open(context: Context, request: Intent) {
        val activity = audioHostActivity(context) as? ComponentActivity ?: return
        val url = request.getStringExtra(VideoRequest.EXTRA_PLAYER_URL) ?: return
        val uri = Uri.parse(url)
        if (!MobsterCommunityMedia.isReference(url) && uri.scheme !in setOf("content", "file") &&
            (uri.scheme !in setOf("http", "https") || uri.host.isNullOrBlank())) return
        close()
        val owner = MobsterFeedOwner.capture()
        val view = ComposeView(activity)
        surface = WeakReference(view)
        active = true
        val observer = object : DefaultLifecycleObserver {
            override fun onDestroy(owner: LifecycleOwner) {
                if (surface.get() === view) close()
            }
        }
        activity.lifecycle.addObserver(observer)
        view.setContent {
            DisposableEffect(view) {
                onDispose { activity.lifecycle.removeObserver(observer) }
            }
            val account by MobsterSession.accountId.collectAsState()
            LaunchedEffect(account) {
                if (!owner.matchesCurrent() && surface.get() === view) {
                    MobsterPlaybackService.stopForSurfaceChange()
                    close()
                }
            }
            MobsterAppTheme {
                VideoRequest.Render(request) { if (surface.get() === view) close() }
            }
        }
        activity.addContentView(view, ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
    }
}
