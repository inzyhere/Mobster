package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.view.ViewGroup
import androidx.activity.ComponentActivity
import androidx.compose.runtime.*
import androidx.compose.ui.platform.ComposeView
import java.lang.ref.WeakReference

/** One foreground watch host; changing presentation never replaces the service media. */
internal object VideoPresentation {
    private class Session(
        activity: ComponentActivity,
        view: ComposeView,
        val owner: MobsterFeedOwner,
        request: Intent
    ) {
        val host = WeakReference(activity)
        val surface = WeakReference(view)
        val requestState = mutableStateOf(Intent(request))
    }
    private var current: Session? = null
    var active by mutableStateOf(false)
        private set

    fun close() {
        val previous = current
        current = null
        active = false
        val view = previous?.surface?.get() ?: return
        view.disposeComposition()
        (view.parent as? ViewGroup)?.removeView(view)
    }

    fun open(context: Context, request: Intent) {
        val activity = audioHostActivity(context) as? ComponentActivity ?: return
        if (activity.isFinishing || activity.isDestroyed) return
        val url = request.getStringExtra(VideoRequest.EXTRA_PLAYER_URL) ?: return
        val uri = Uri.parse(url)
        if (!MobsterCommunityMedia.isReference(url) && uri.scheme !in setOf("content", "file") &&
            (uri.scheme !in setOf("http", "https") || uri.host.isNullOrBlank())) return
        if (!request.getBooleanExtra(VideoRequest.EXTRA_ATTACH_ACTIVE_VIDEO, false)) {
            MobsterPlaybackService.selectExplicitVideo(url)
        }
        val previous = current
        if (previous != null && previous.host.get() === activity &&
            previous.surface.get()?.parent != null && previous.owner.matchesCurrent()) {
            // Retain the host and its captured portrait/inset policy during queue changes.
            previous.requestState.value = Intent(request)
            return
        }
        close()
        val view = ComposeView(activity)
        val session = Session(activity, view, MobsterFeedOwner.capture(), request)
        current = session
        active = true
        view.setContent {
            DisposableEffect(view) {
                onDispose {
                    if (current === session) {
                        current = null
                        active = false
                    }
                }
            }
            val account by MobsterSession.accountId.collectAsState()
            LaunchedEffect(account) {
                if (!session.owner.matchesCurrent() && current === session) {
                    MobsterPlaybackService.stopForSurfaceChange()
                    close()
                }
            }
            MobsterAppTheme {
                VideoRequest.Render(session.requestState.value) { if (current === session) close() }
            }
        }
        activity.addContentView(view, ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
    }
}
