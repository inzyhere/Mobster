package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.view.ViewGroup
import android.view.MotionEvent
import android.widget.FrameLayout
import androidx.compose.ui.geometry.Rect
import androidx.activity.ComponentActivity
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.launch
import androidx.compose.runtime.*
import androidx.compose.ui.platform.ComposeView
import java.lang.ref.WeakReference

/** A compact watch overlay must not intercept touches meant for the underlying feed. */
internal class MobsterWatchHostLayout(context: Context) : FrameLayout(context) {
    var interactiveBounds: Rect? = null
    override fun dispatchTouchEvent(event: MotionEvent): Boolean {
        if (event.actionMasked == MotionEvent.ACTION_DOWN) {
            val bounds = interactiveBounds
            if (bounds != null) {
                val offset = IntArray(2)
                getLocationInWindow(offset)
                if (!bounds.contains(androidx.compose.ui.geometry.Offset(
                        event.x + offset[0], event.y + offset[1]))) return false
            }
        }
        return super.dispatchTouchEvent(event)
    }
}

/** One foreground watch host; changing presentation never replaces the service media. */
internal object VideoPresentation {
    private class Session(
        activity: ComponentActivity,
        view: ComposeView,
        layout: MobsterWatchHostLayout,
        val owner: MobsterFeedOwner,
        request: Intent
    ) {
        val host = WeakReference(activity)
        val surface = WeakReference(view)
        val container = WeakReference(layout)
        val requestState = mutableStateOf(Intent(request))
        val window = MobsterWatchWindow(activity)
    }
    private var current: Session? = null
    private var requestEpoch = 0L
    var active by mutableStateOf(false)
        private set

    fun cancelPendingSourceLookup() { requestEpoch++ }

    fun close() {
        cancelPendingSourceLookup()
        val previous = current
        current = null
        active = false
        previous?.window?.release()
        previous?.surface?.get()?.disposeComposition()
        val layout = previous?.container?.get() ?: return
        (layout.parent as? ViewGroup)?.removeView(layout)
    }

    /** Detach a watch host for an in-app Activity transition. Only known, current-owner
     * handoff metadata qualifies for retaining service playback across that transition. */
    fun releaseForNavigation(): Boolean {
        val session = current ?: return false
        val url = session.requestState.value.getStringExtra(VideoRequest.EXTRA_PLAYER_URL)
        val canRetain = session.owner.matchesCurrent() &&
            url != null && MobsterVideoHandoff.nativeFor(url) != null
        close()
        return canRetain
    }

    fun setFullscreen(context: Context, enabled: Boolean) {
        val session = current ?: return
        if (session.host.get() === audioHostActivity(context)) session.window.update(enabled)
    }

    fun updateInteractiveBounds(context: Context, bounds: Rect) {
        val session = current ?: return
        if (session.host.get() === audioHostActivity(context)) {
            session.container.get()?.interactiveBounds = bounds
        }
    }

    fun open(context: Context, request: Intent) {
        val activity = audioHostActivity(context) as? ComponentActivity ?: return
        if (activity.isFinishing || activity.isDestroyed) return
        val ticket = ++requestEpoch
        val owner = MobsterFeedOwner.capture()
        val captured = Intent(request)
        val selectedUrl = captured.getStringExtra(VideoRequest.EXTRA_PLAYER_URL).orEmpty()
        if (captured.getStringExtra(VideoRequest.EXTRA_PLAYER_SURFACE) !in setOf("music", "live", "shorts") &&
            !captured.getBooleanExtra(VideoRequest.EXTRA_ATTACH_ACTIVE_VIDEO, false) &&
            MobsterMediaSurfacePolicy.shortCandidate(selectedUrl, 0)) {
            launchSingleShort(context, selectedUrl,
                captured.getStringExtra(VideoRequest.EXTRA_PLAYER_TITLE).orEmpty(),
                captured.getStringExtra(VideoRequest.EXTRA_PLAYER_UPLOADER).orEmpty(),
                captured.getStringExtra(VideoRequest.EXTRA_PLAYER_PLATFORM).orEmpty(),
                captured.getStringExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL).orEmpty(),
                channelId = captured.getStringExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_ID).orEmpty())
            return
        }
        if (MobsterPublicDomainMirror.eligible(captured)) {
            activity.lifecycleScope.launch {
                val original = captured.getStringExtra(VideoRequest.EXTRA_PLAYER_URL) ?: return@launch
                val page = MobsterPublicDomainMirror.find(context, original)
                if (ticket != requestEpoch || !owner.matchesCurrent() || activity.isFinishing || activity.isDestroyed ||
                    !activity.lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) return@launch
                openResolved(context, if (page != null) MobsterPublicDomainMirror.rewrite(captured, page) else captured)
            }
            return
        }
        openResolved(context, captured)
    }

    private fun openResolved(context: Context, request: Intent) {
        val activity = audioHostActivity(context) as? ComponentActivity ?: return
        if (activity.isFinishing || activity.isDestroyed) return
        val url = request.getStringExtra(VideoRequest.EXTRA_PLAYER_URL) ?: return
        val uri = Uri.parse(url)
        if (!MobsterCommunityMedia.isReference(url) && uri.scheme !in setOf("content", "file") &&
            (uri.scheme !in setOf("http", "https") || uri.host.isNullOrBlank())) return
        val resolvedRequest = Intent(request)
        val contentContext = CatalogContentContext.fromJsonString(
            request.getStringExtra(VideoRequest.EXTRA_PLAYER_CONTENT_CONTEXT).orEmpty()
        )
        if (!request.hasExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON)) {
            val retained = MobsterVideoHandoff.nativeFor(url)
            if (retained != null && retained.item.contentContext == contentContext &&
                VideoHandoffRetentionPolicy.sameOccurrence(retained.offlinePlaylistId, retained.offlinePlaylistPosition,
                    request.getStringExtra(VideoRequest.EXTRA_OFFLINE_PLAYLIST_ID),
                    request.getIntExtra(VideoRequest.EXTRA_OFFLINE_PLAYLIST_POSITION, -1).takeIf { it >= 0 })) {
                resolvedRequest.putExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON, encodePlayerQueue(retained.queue))
            }
        }
        if (!request.getBooleanExtra(VideoRequest.EXTRA_ATTACH_ACTIVE_VIDEO, false))
            MobsterPlaybackService.selectExplicitVideo(url, contentContext)
        val previous = current
        if (previous != null && previous.host.get() === activity &&
            previous.container.get()?.parent != null && previous.owner.matchesCurrent()) {
            // Retain the host and its captured portrait/inset policy during queue changes.
            previous.requestState.value = resolvedRequest
            return
        }
        close()
        val view = ComposeView(activity)
        val layout = MobsterWatchHostLayout(activity)
        layout.addView(view, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        val session = Session(activity, view, layout, MobsterFeedOwner.capture(), resolvedRequest)
        current = session
        active = true
        view.setContent {
            DisposableEffect(view) {
                onDispose {
                    if (current === session) {
                        session.window.release()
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
                VideoRequest.Render(session.requestState.value) {
                    if (current === session) {
                        close()
                        MobsterPlaybackService.restoreSuspendedMusicIfIdle()
                    }
                }
            }
        }
        activity.addContentView(layout, ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
    }
}
