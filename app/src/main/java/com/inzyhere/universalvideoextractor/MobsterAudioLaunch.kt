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
    else if (local == null) parseMusicSourceQueue(intent.getStringExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON).orEmpty())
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

/** Queue actions share the same service as normal playback on every discovery surface. */
internal fun enqueueMusicFromUi(context: Context, track: PlayerQueueItem, owner: String?,
                                next: Boolean, playWhenEmpty: () -> Unit) {
    if (MobsterSession.accountId.value != owner) return
    when (MobsterPlaybackService.enqueueMusic(track, next)) {
        MobsterPlaybackService.QueueInsertResult.NO_SESSION -> playWhenEmpty()
        MobsterPlaybackService.QueueInsertResult.ADDED ->
            android.widget.Toast.makeText(context, if (next) "Playing next" else "Added to queue", android.widget.Toast.LENGTH_SHORT).show()
        MobsterPlaybackService.QueueInsertResult.REJECTED ->
            android.widget.Toast.makeText(context, "Queue unavailable or full", android.widget.Toast.LENGTH_SHORT).show()
    }
}

private fun validMusicSourceUrl(raw: String): Boolean {
    if (raw.length !in 1..2048 || MobsterPlaybackRouter.youtubeVideoId(raw) != null) return false
    val uri = Uri.parse(raw)
    return uri.scheme in setOf("https", "http") && !uri.host.isNullOrBlank() && uri.userInfo == null &&
        (uri.port == -1 || uri.port == if (uri.scheme == "https") 443 else 80)
}

/** Music handoff preserves occurrences; unlike video queue transport, it does not collapse duplicate URLs. */
internal fun encodeMusicSourceQueue(tracks: List<PlayerQueueItem>): String {
    val rows = org.json.JSONArray()
    var size = 2
    for (track in tracks.take(100)) {
        if (!validMusicSourceUrl(track.url)) continue
        val row = org.json.JSONObject().put("url", track.url).put("title", track.title.take(300))
            .put("thumbnail", track.thumbnail.take(2048)).put("uploader", track.uploader.take(160))
            .put("platform", track.platform.take(80)).put("artist", track.artist.take(160))
            .put("album", track.album.take(160)).put("genre", track.genre.take(80))
            .put("channelId", track.channelId.take(180)).put("channelUrl", track.channelUrl.take(2048))
        size += row.toString().length + 1
        if (size > 100_000) break
        rows.put(row)
    }
    return rows.toString()
}

internal fun parseMusicSourceQueue(raw: String): List<PlayerQueueItem> = runCatching {
    if (raw.length > 100_000) return emptyList()
    val rows = org.json.JSONArray(raw)
    (0 until minOf(rows.length(), 100)).mapNotNull { index ->
        val row = rows.optJSONObject(index) ?: return@mapNotNull null
        val url = row.optString("url")
        if (!validMusicSourceUrl(url)) return@mapNotNull null
        PlayerQueueItem(url = url, title = row.optString("title").take(300),
            thumbnail = row.optString("thumbnail").take(2048), uploader = row.optString("uploader").take(160),
            platform = row.optString("platform").take(80), artist = row.optString("artist").take(160),
            album = row.optString("album").take(160), genre = row.optString("genre").take(80),
            channelId = row.optString("channelId").take(180), channelUrl = row.optString("channelUrl").take(2048))
    }
}.getOrDefault(emptyList())

/** One-shot in-app creator navigation, scoped to the originating music account. */
internal object MobsterMusicNavigation {
    data class Creator(val owner: String?, val id: String, val title: String)
    private val pendingCreator = MutableStateFlow<Creator?>(null)
    val creator = pendingCreator.asStateFlow()

    fun openCreator(context: Context, owner: String?, id: String, title: String) {
        if (owner != MobsterSession.accountId.value ||
            runCatching { java.util.UUID.fromString(id).toString() == id }.getOrDefault(false).not()) return
        pendingCreator.value = Creator(owner, id, title.take(200))
        context.startActivity(Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            .putExtra(MainActivity.EXTRA_OPEN_TAB, 12))
    }

    fun take(request: Creator, owner: String?): Creator? {
        if (pendingCreator.value !== request) return null
        pendingCreator.value = null
        return request.takeIf { it.owner == owner && owner == MobsterSession.accountId.value }
    }
}
