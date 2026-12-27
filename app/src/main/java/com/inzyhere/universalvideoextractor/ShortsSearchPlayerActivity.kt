package com.inzyhere.universalvideoextractor

import android.os.Bundle
import android.content.Context
import android.content.Intent
import android.widget.Toast
import org.json.JSONObject
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import org.json.JSONArray

/**
 * A search-scoped Shorts session. It reuses the same shared player/preload
 * coordinator as the main Shorts feed, but keeps the user's search ordering.
 */
class ShortsSearchPlayerActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (intent.hasExtra(EXTRA_EXPECTED_GENERATION) &&
            (intent.getLongExtra(EXTRA_EXPECTED_GENERATION, -1L) != MobsterSession.sessionGeneration.value ||
                intent.getStringExtra(EXTRA_EXPECTED_OWNER) != MobsterSession.accountId.value.orEmpty())) {
            finish()
            return
        }
        val localOnly = intent.getBooleanExtra(EXTRA_LOCAL_ONLY,false)
        val itemsJson = intent.getStringExtra(EXTRA_ITEMS).orEmpty()
        val itemsArray = runCatching { JSONArray(itemsJson) }.getOrDefault(JSONArray())
        val videos = buildList {
            for (index in 0 until itemsArray.length()) {
                val item = itemsArray.optJSONObject(index) ?: continue
                val url = item.optString("url")
                if (if (localOnly) !ShortsEntrypointPolicy.localUri(url) else !ShortsEntrypointPolicy.safeUrl(url)) continue
                if (MobsterCommunityMedia.isReference(url) && MobsterSession.accountId.value == null) continue
                add(
                    ShortFeedVideo(
                        url = url,
                        title = item.optString("title", "Short video"),
                        thumbnail = item.optString("thumbnail"),
                        uploader = item.optString("uploader"),
                        platform = item.optString("platform", "Video"),
                        duration = item.optInt("duration"),
                        creatorFollowers = item.optLong("channel_follower_count"),
                        channelId = item.optString("channel_id"),
                        channelUrl = item.optString("channel_url"),
                        creatorAvatar = item.optString("creator_avatar"),
                        likeCount = item.optLong("like_count"),
                        width = item.optInt("width"),
                        height = item.optInt("height")
                    )
                )
            }
        }
        if (videos.isEmpty()) {
            finish()
            return
        }
        val initialIndex = intent.getIntExtra(EXTRA_INITIAL_INDEX, 0).coerceIn(0, videos.lastIndex)
        setContent {
            MobsterAppTheme {
                ShortsFeedScreen(
                    initialVideos = videos,
                    initialIndex = initialIndex,
                    onBack = { finish() }
                )
            }
        }
    }

    companion object {
        const val EXTRA_ITEMS = "com.inzyhere.mobster.SHORTS_SEARCH_ITEMS"
        const val EXTRA_INITIAL_INDEX = "com.inzyhere.mobster.SHORTS_SEARCH_INITIAL_INDEX"
        const val EXTRA_EXPECTED_OWNER = "mobster.shorts.EXPECTED_OWNER"
        const val EXTRA_EXPECTED_GENERATION = "mobster.shorts.EXPECTED_GENERATION"
        const val EXTRA_LOCAL_ONLY = "mobster.shorts.LOCAL_ONLY"
    }
}

/** One bounded explicit entry for home, search, native cards and known history Shorts. */
internal fun launchShortsSession(context: Context, queue: JSONArray, index: Int, allowLocal: Boolean = false): Boolean {
    fun eligibleUrl(url: String) = if (allowLocal) ShortsEntrypointPolicy.localUri(url) else ShortsEntrypointPolicy.safeUrl(url)
    val selected = queue.optJSONObject(index)?.optString("url").orEmpty()
    if (!eligibleUrl(selected)) {
        Toast.makeText(context, "Could not open this Short.", Toast.LENGTH_SHORT).show()
        return false
    }
    val rows = (0 until queue.length()).mapNotNull(queue::optJSONObject)
        .filter { row ->
            val url = row.optString("url")
            eligibleUrl(url) &&
                (!MobsterCommunityMedia.isReference(url) || MobsterSession.accountId.value != null)
        }.distinctBy { it.optString("url") }.let { if(allowLocal) it.filter { row -> row.optString("url")==selected } else it }
    val selectedRow = rows.indexOfFirst { it.optString("url") == selected }
    if (selectedRow < 0) {
        Toast.makeText(context, "Could not open this Short.", Toast.LENGTH_SHORT).show()
        return false
    }
    val start = (selectedRow - 10).coerceAtLeast(0)
    val safe = JSONArray()
    for (row in rows.drop(start).take(32)) {
        val item = JSONObject()
        for ((field, limit) in listOf("url" to 2048, "title" to 300, "thumbnail" to 2048,
            "uploader" to 200, "platform" to 80, "channel_id" to 180, "channel_url" to 2048,
            "creator_avatar" to 2048)) item.put(field, row.optString(field).take(limit))
        for (field in listOf("duration", "width", "height"))
            item.put(field, row.optLong(field).coerceIn(0L, Int.MAX_VALUE.toLong()))
        for (field in listOf("channel_follower_count", "like_count"))
            item.put(field, row.optLong(field).coerceAtLeast(0L))
        safe.put(item)
    }
    // Only a deliberate Short selection yields music. Merely opening the
    // browse tab retains the existing music session until an explicit Play.
    VideoPresentation.close()
    MobsterPlaybackService.yieldMusicToShorts()
    MobsterPlaybackService.stopForSurfaceChange()
    return runCatching {
        context.startActivity(Intent(context, ShortsSearchPlayerActivity::class.java)
            .putExtra(ShortsSearchPlayerActivity.EXTRA_ITEMS, safe.toString())
            .putExtra(ShortsSearchPlayerActivity.EXTRA_INITIAL_INDEX, selectedRow - start)
            .putExtra(ShortsSearchPlayerActivity.EXTRA_EXPECTED_OWNER, MobsterSession.accountId.value.orEmpty())
            .putExtra(ShortsSearchPlayerActivity.EXTRA_EXPECTED_GENERATION, MobsterSession.sessionGeneration.value)
            .putExtra(ShortsSearchPlayerActivity.EXTRA_LOCAL_ONLY,allowLocal).apply {
                if (allowLocal) {
                    data=android.net.Uri.parse(selected)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
            })
        true
    }.getOrElse {
        Toast.makeText(context, "Could not open this Short.", Toast.LENGTH_SHORT).show()
        false
    }
}

internal fun launchSingleShort(context: Context, url: String, title: String, uploader: String,
                               platform: String, thumbnail: String = "", duration: Int = 0,
                               channelId: String = ""): Boolean =
    launchShortsSession(context, JSONArray().put(JSONObject().put("url", url).put("title", title)
        .put("uploader", uploader).put("platform", platform).put("thumbnail", thumbnail)
        .put("duration", duration).put("channel_id", channelId)), 0)

/** Unknown historical media stays in its established player. Only canonical
 * short pages or actual account-scoped short playback choose Shorts. */
internal fun launchHistoryShortIfKnown(context: Context, entry: WatchHistoryEntry): Boolean {
    if (MobsterCommunityMedia.isReference(entry.url)) return false // Current native metadata is authoritative.
    val canonical = MobsterFeedRestore.publicPage(entry.url) &&
        ShortsEntrypointPolicy.canonicalShort(entry.url)
    if (!canonical && !FeedEngagement.lastObservedPlaybackWasShort(entry.url)) return false
    launchSingleShort(context, entry.url, entry.title, entry.uploader, entry.platform, entry.thumbnail)
    return true
}
