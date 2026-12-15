package com.inzyhere.universalvideoextractor

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.net.Uri
import android.os.SystemClock
import java.lang.ref.WeakReference
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

internal data class MobsterAudioStart(
    val initial: PlayerQueueItem, val queue: List<PlayerQueueItem>, val local: Uri?, val attach: Boolean
)

internal fun parseMobsterAudioStart(intent: Intent): MobsterAudioStart? {
    val local = intent.data?.takeIf { it.scheme in setOf("content", "file") }
    val attach = intent.getBooleanExtra(MobsterAudioPlayerActivity.EXTRA_ATTACH_ACTIVE, false)
    val initial = PlayerQueueItem(
        url = local?.toString() ?: intent.getStringExtra(VideoRequest.EXTRA_PLAYER_URL).orEmpty(),
        title = intent.getStringExtra(VideoRequest.EXTRA_PLAYER_TITLE).orEmpty().ifBlank { "Now playing" },
        thumbnail = intent.getStringExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL).orEmpty(),
        uploader = intent.getStringExtra(VideoRequest.EXTRA_PLAYER_UPLOADER).orEmpty(),
        platform = intent.getStringExtra(VideoRequest.EXTRA_PLAYER_PLATFORM).orEmpty(),
        artist = intent.getStringExtra(MobsterAudioPlayerActivity.EXTRA_ARTIST).orEmpty(),
        album = intent.getStringExtra(MobsterAudioPlayerActivity.EXTRA_ALBUM).orEmpty(),
        channelId = intent.getStringExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_ID).orEmpty()
            .ifBlank { intent.getStringExtra(MobsterAudioPlayerActivity.EXTRA_CREATOR_ID).orEmpty() },
        channelUrl = intent.getStringExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_URL).orEmpty()
    )
    if (local == null && !attach && initial.url.isBlank()) return null
    val initialQueue = if (MobsterMusicFeedApi.contentId(initial.url) != null)
        MobsterMusicFeedApi.parseQueue(intent.getStringExtra(MobsterAudioPlayerActivity.EXTRA_FEED_QUEUE).orEmpty())
    else if (local == null) parsePlayerQueue(intent.getStringExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON).orEmpty())
        else runCatching {
            val items = org.json.JSONArray(intent.getStringExtra(MobsterAudioPlayerActivity.EXTRA_LOCAL_QUEUE).orEmpty())
            (0 until minOf(items.length(), 100)).mapNotNull { index ->
                val item = items.optJSONObject(index) ?: return@mapNotNull null
                val uri = Uri.parse(item.optString("uri"))
                if (uri.scheme != "content") null else PlayerQueueItem(url = uri.toString(),
                    title = item.optString("title").take(300), platform = "Local")
            }
        }.getOrDefault(emptyList())

    return MobsterAudioStart(initial, initialQueue, local, attach)
}

internal fun audioHostActivity(context: Context): Activity? {
    var cursor: Context = context
    while (cursor is ContextWrapper) {
        if (cursor is Activity) return cursor
        val next = cursor.baseContext
        if (next === cursor) return null
        cursor = next
    }
    return cursor as? Activity
}

/** In-process launch request for known Compose hosts. No playback grants are
 * copied into persisted state. Other activity routes keep their existing fallback. */
internal object MobsterAudioLaunch {
    data class Request(val host: WeakReference<Activity>, val start: MobsterAudioStart,
                       val owner: MobsterFeedOwner, val issued: Long = SystemClock.elapsedRealtime())
    private val readyHosts = java.util.WeakHashMap<Activity, Boolean>()
    fun registerHost(context: Context, ready: Boolean) {
        val host = audioHostActivity(context) ?: return
        if (ready) readyHosts[host] = true else readyHosts.remove(host)
    }
    private val pending = MutableStateFlow<Request?>(null)
    val requests = pending.asStateFlow()
    fun submit(context: Context, intent: Intent): Boolean {
        val activity = audioHostActivity(context) ?: return false
        if (activity !is MainActivity && activity !is DiscoverySearchActivity) return false
        if (readyHosts[activity] != true) return false
        val start = parseMobsterAudioStart(intent) ?: return false
        if (start.attach) return false
        pending.value = Request(WeakReference(activity), start, MobsterFeedOwner.capture())
        return true
    }
    fun take(context: Context, request: Request): MobsterAudioStart? {
        if (pending.value !== request) return null
        if (request.host.get() !== audioHostActivity(context)) return null
        pending.value = null
        return request.start.takeIf { request.owner.matchesCurrent() &&
            SystemClock.elapsedRealtime() - request.issued in 0L..15_000L }
    }
}

internal fun launchMobsterAudioOrActivity(context: Context, intent: Intent) {
    if (intent.action == VideoRequest.ACTION) {
        if (intent.getStringExtra(VideoRequest.EXTRA_PLAYER_SURFACE) == "music") {
            intent.setClass(context, MobsterAudioPlayerActivity::class.java)
            intent.action = null
        } else {
            VideoPresentation.open(context, intent)
            return
        }
    }
    if (intent.component?.className == MobsterAudioPlayerActivity::class.java.name &&
        MobsterAudioLaunch.submit(context, intent)) return
    context.startActivity(intent)
}
