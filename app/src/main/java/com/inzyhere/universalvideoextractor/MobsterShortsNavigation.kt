package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.media.MediaMetadataRetriever
import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject

/** All explicit short selections enter the existing account-scoped Shorts session. */
internal fun launchNativeProfileShorts(context: Context, posts: List<NativePost>, selected: NativePost) {
    val shorts = (posts.filter { it.public && it.isKnownShort } + selected).distinctBy { it.id }
    val queue = JSONArray()
    shorts.forEach { post ->
        queue.put(JSONObject().put("url",post.reference).put("title",post.title)
            .put("uploader",post.creator).put("platform","Mobster").put("channel_id",post.creatorId)
            .put("duration",post.duration))
    }
    launchShortsSession(context,queue,shorts.indexOfFirst { it.id==selected.id })
}

internal fun isShortPlaybackIntent(request: Intent): Boolean {
    val url = request.getStringExtra(VideoRequest.EXTRA_PLAYER_URL).orEmpty()
    val surface = request.getStringExtra(VideoRequest.EXTRA_PLAYER_SURFACE).orEmpty()
    val explicit = if (request.hasExtra(VideoRequest.EXTRA_PLAYER_IS_SHORT))
        request.getBooleanExtra(VideoRequest.EXTRA_PLAYER_IS_SHORT,false) else null
    val live = surface == "live" || !request.getStringExtra(VideoRequest.EXTRA_MOBSTER_LIVE_STREAM_ID).isNullOrBlank()
    return ShortsEntrypointPolicy.routeShort(url,explicit,
        if (MobsterCommunityMedia.isReference(url) && explicit == null) 0 else request.getIntExtra(VideoRequest.EXTRA_PLAYER_DURATION_SECONDS,0),
        explicit == null && !MobsterCommunityMedia.isReference(url) && FeedEngagement.lastObservedPlaybackWasShort(url), live, surface == "music")
}

internal fun launchShortPlaybackIntent(context: Context, request: Intent, local: Boolean = false, duration: Int = 0): Boolean {
    val url=request.getStringExtra(VideoRequest.EXTRA_PLAYER_URL).orEmpty()
    val queue = JSONArray().put(JSONObject().put("url",url)
        .put("title",request.getStringExtra(VideoRequest.EXTRA_PLAYER_TITLE).orEmpty())
        .put("thumbnail",request.getStringExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL).orEmpty())
        .put("uploader",request.getStringExtra(VideoRequest.EXTRA_PLAYER_UPLOADER).orEmpty())
        .put("platform",request.getStringExtra(VideoRequest.EXTRA_PLAYER_PLATFORM).orEmpty())
        .put("channel_id",request.getStringExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_ID).orEmpty())
        .put("channel_url",request.getStringExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_URL).orEmpty())
        .put("creator_avatar",request.getStringExtra(VideoRequest.EXTRA_PLAYER_CREATOR_AVATAR).orEmpty())
        .put("duration",duration.takeIf { it>0 } ?: request.getIntExtra(VideoRequest.EXTRA_PLAYER_DURATION_SECONDS,0)))
    if (!local) parsePlayerQueue(request.getStringExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON).orEmpty())
        .filter { ShortsEntrypointPolicy.routeShort(it.url,it.isShort,it.durationSeconds,false,false,false) }
        .forEach { item -> queue.put(JSONObject().put("url",item.url).put("title",item.title)
            .put("thumbnail",item.thumbnail).put("uploader",item.uploader).put("platform",item.platform)
            .put("channel_id",item.channelId).put("channel_url",item.channelUrl)
            .put("creator_avatar",item.creatorAvatar).put("duration",item.durationSeconds)) }
    return launchShortsSession(context,queue,0, allowLocal=local)
}

/** Inspect an explicitly selected local clip only; no provider or cloud request. */
internal fun localShortDuration(context: Context, raw: String): Int? {
    if (!ShortsEntrypointPolicy.localUri(raw)) return null
    val retriever=MediaMetadataRetriever()
    return try {
        retriever.setDataSource(context,Uri.parse(raw))
        val milliseconds=retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull() ?: return null
        val hasVideo=retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_HAS_VIDEO)=="yes" ||
            (retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH)?.toIntOrNull() ?: 0)>0
        if (hasVideo && milliseconds in 1..180_000L) ((milliseconds+999)/1000).toInt() else null
    } catch (_: Exception) { null }
    finally { runCatching { retriever.release() } }
}
