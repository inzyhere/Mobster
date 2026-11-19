package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.pager.VerticalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.OpenInNew
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.source.MergingMediaSource
import androidx.media3.ui.PlayerView
import coil.compose.AsyncImage
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONObject

private data class ShortFeedVideo(
    val url: String, val title: String, val thumbnail: String,
    val uploader: String, val platform: String, val duration: Int
)

@Composable
fun ShortsFeedScreen(modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var videos by remember { mutableStateOf(emptyList<ShortFeedVideo>()) }
    var loading by remember { mutableStateOf(true) }
    var page by remember { mutableIntStateOf(0) }
    var hasMore by remember { mutableStateOf(true) }
    var autoScroll by remember {
        mutableStateOf(context.getSharedPreferences("mobster_shorts", Context.MODE_PRIVATE)
            .getBoolean("auto_scroll", false))
    }
    val pager = rememberPagerState(pageCount = { videos.size })
    var error by remember { mutableStateOf("") }

    suspend fun load(nextPage: Int, append: Boolean) {
        if (loading && append) return
        loading = true
        error = ""
        try {
            val raw = withContext(Dispatchers.IO) {
                ensureVidzapPython(context)
                val profile = FeedEngagement.profile(context)
                Python.getInstance().getModule("feed_bridge")
                    .callAttr("search_videos", "popular short videos reels shorts", 24, nextPage,
                        profile.toString(), "shorts").toString()
            }
            val json = JSONObject(raw)
            if (!json.optBoolean("ok")) {
                error = json.optString("error", "Short videos are temporarily unavailable.")
            } else {
                val array = json.optJSONArray("videos")
                val incoming = buildList {
                    if (array != null) for (i in 0 until array.length()) {
                        val item = array.optJSONObject(i) ?: continue
                        val url = item.optString("url")
                        val duration = item.optInt("duration")
                        val shortUrl = url.contains("/reel/", true) ||
                            url.contains("/shorts/", true) ||
                            url.contains("tiktok.com", true) ||
                            url.contains("fb.watch", true) ||
                            url.contains("/watch/", true)
                        if ((url.startsWith("https://") || url.startsWith("http://")) && (duration == 0 || duration <= 180 || shortUrl)) {
                            add(ShortFeedVideo(url, item.optString("title", "Short video"),
                                item.optString("thumbnail"), item.optString("uploader"),
                                item.optString("platform", "Video"), duration))
                        }
                    }
                }
                videos = (if (append) videos + incoming else incoming).distinctBy { it.url }
                page = nextPage
                hasMore = json.optBoolean("has_more", false) && incoming.isNotEmpty()
                if (videos.isEmpty()) error = "No short videos were returned by the available public sources."
            }
        } catch (t: Throwable) {
            error = "Couldn't load short videos. Check your connection and retry."
            android.util.Log.e("MobsterShorts", "Short feed failed", t)
        } finally {
            loading = false
        }
    }

    LaunchedEffect(Unit) { load(0, false) }
    var lastPage by remember { mutableIntStateOf(-1) }
    LaunchedEffect(pager.currentPage, videos.size, hasMore, loading) {
        val current = videos.getOrNull(pager.currentPage)
        if (current != null && lastPage != pager.currentPage) {
            if (lastPage >= 0) videos.getOrNull(lastPage)?.let { previous ->
                FeedEngagement.record(context, "swipe_away", previous.url, previous.title,
                    previous.uploader, previous.platform)
            }
            FeedEngagement.record(context, "impression", current.url, current.title,
                current.uploader, current.platform)
            lastPage = pager.currentPage
        }
        if (videos.isNotEmpty() && pager.currentPage >= videos.size - 3 && hasMore && !loading) {
            load(page + 1, true)
        }
    }

    Box(modifier.fillMaxSize().background(Color.Black)) {
        if (videos.isEmpty() && loading) {
            Column(Modifier.fillMaxSize().padding(18.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                repeat(2) {
                    Box(Modifier.fillMaxWidth().weight(1f).background(Color.DarkGray, RoundedCornerShape(18.dp))) {
                        Column(Modifier.align(Alignment.BottomStart).padding(18.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Box(Modifier.fillMaxWidth(.72f).height(13.dp).background(Color.Gray, RoundedCornerShape(8.dp)))
                            Box(Modifier.fillMaxWidth(.42f).height(10.dp).background(Color.Gray, RoundedCornerShape(8.dp)))
                        }
                    }
                }
            }
        } else if (videos.isNotEmpty()) {
            VerticalPager(state = pager, modifier = Modifier.fillMaxSize(), beyondViewportPageCount = 1) { index ->
                val video = videos[index]
                ShortVideoPage(
                    video = video,
                    onEnded = {
                        FeedEngagement.record(context, "watch_complete", video.url, video.title,
                            video.uploader, video.platform, value = video.duration.toLong())
                        if (autoScroll && index < videos.lastIndex) {
                            scope.launch { pager.animateScrollToPage(index + 1) }
                        }
                    },
                    onLike = { FeedEngagement.record(context, "like", video.url, video.title, video.uploader, video.platform) },
                    onDislike = { FeedEngagement.record(context, "dislike", video.url, video.title, video.uploader, video.platform) },
                    onSave = { FeedEngagement.record(context, "save", video.url, video.title, video.uploader, video.platform) },
                    onNotInterested = { FeedEngagement.record(context, "not_interested", video.url, video.title, video.uploader, video.platform) },
                    onDownload = {
                        context.startActivity(Intent(context, SearchActivity::class.java).putExtra(
                            SearchActivity.EXTRA_ANALYZE_URL, video.url))
                    },
                    onOpen = {
                        context.startActivity(Intent(context, VideoPlayerActivity::class.java).apply {
                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_URL, video.url)
                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, video.title)
                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_THUMBNAIL, video.thumbnail)
                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_UPLOADER, video.uploader)
                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_PLATFORM, video.platform)
                        })
                    }
                )
            }
        } else {
            Column(Modifier.align(Alignment.Center).padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Text(error.ifBlank { "Shorts unavailable" }, color = Color.White)
                IconButton(onClick = { scope.launch { load(0, false) } }) {
                    Icon(Icons.Outlined.Refresh, contentDescription = "Retry", tint = Color.White)
                }
            }
        }

        Row(
            Modifier.align(Alignment.TopCenter).fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text("Shorts", color = Color.White, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            Spacer(Modifier.weight(1f))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Auto-scroll", color = Color.White, style = MaterialTheme.typography.labelMedium)
                Switch(checked = autoScroll, onCheckedChange = {
                    autoScroll = it
                    context.getSharedPreferences("mobster_shorts", Context.MODE_PRIVATE)
                        .edit().putBoolean("auto_scroll", it).apply()
                })
            }
        }
        if (loading && videos.isNotEmpty()) {
            LinearProgressIndicator(Modifier.align(Alignment.BottomCenter).fillMaxWidth())
        }
    }
}

@Composable
private fun ShortVideoPage(
    video: ShortFeedVideo, onEnded: () -> Unit, onLike: () -> Unit, onDislike: () -> Unit,
    onSave: () -> Unit, onNotInterested: () -> Unit, onDownload: () -> Unit, onOpen: () -> Unit
) {
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        ShortInlinePlayer(video.url, Modifier.fillMaxSize(), onEnded)
        Column(Modifier.align(Alignment.BottomStart).fillMaxWidth().padding(start = 18.dp, end = 82.dp, bottom = 34.dp)) {
            Text(video.platform, color = Color.White, style = MaterialTheme.typography.labelMedium)
            Text(video.title, color = Color.White, style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.SemiBold, maxLines = 3, overflow = TextOverflow.Ellipsis)
            Text(video.uploader, color = Color.White.copy(alpha = .75f), style = MaterialTheme.typography.bodySmall)
        }
        Column(Modifier.align(Alignment.CenterEnd).padding(end = 12.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            IconButton(onClick = onLike) { Text("♥", color = Color.White) }
            IconButton(onClick = onDislike) { Text("↓", color = Color.White) }
            IconButton(onClick = onSave) { Text("☆", color = Color.White) }
            IconButton(onClick = onNotInterested) { Text("×", color = Color.White) }
            IconButton(onClick = onDownload) {
                Icon(Icons.Outlined.Download, contentDescription = "Download", tint = Color.White)
            }
            IconButton(onClick = onOpen) {
                Icon(Icons.Outlined.OpenInNew, contentDescription = "Open player", tint = Color.White)
            }
        }
    }
}

@Composable
private fun ShortInlinePlayer(pageUrl: String, modifier: Modifier, onEnded: () -> Unit) {
    val context = LocalContext.current
    var stream by remember(pageUrl) { mutableStateOf("") }
    var videoTrack by remember(pageUrl) { mutableStateOf("") }
    var audioTrack by remember(pageUrl) { mutableStateOf("") }
    var failure by remember(pageUrl) { mutableStateOf("") }
    LaunchedEffect(pageUrl) {
        try {
            val raw = withContext(Dispatchers.IO) {
                ensureVidzapPython(context)
                Python.getInstance().getModule("feed_bridge").callAttr("resolve_playback_url", pageUrl).toString()
            }
            val result = JSONObject(raw)
            if (result.optBoolean("ok")) {
                stream = result.optString("url")
                videoTrack = result.optString("video_url")
                audioTrack = result.optString("audio_url")
            } else failure = result.optString("error", "This source cannot be played here.")
        } catch (t: Throwable) {
            failure = t.message ?: "Playback unavailable"
        }
    }
    if (stream.isBlank() && (videoTrack.isBlank() || audioTrack.isBlank())) {
        Box(modifier, contentAlignment = Alignment.Center) {
            if (failure.isBlank()) CircularProgressIndicator(color = Color.White)
            else Text(failure, Modifier.padding(24.dp), color = Color.White)
        }
    } else {
        val player = remember(stream, videoTrack, audioTrack) { ExoPlayer.Builder(context).build() }
        LaunchedEffect(player) {
            var lastRecordedSecond = 0L
            while (true) {
                if (player.isPlaying) {
                    val second = player.currentPosition / 1000L
                    if (second >= lastRecordedSecond + 5L) {
                        FeedEngagement.record(context, "watch_duration", pageUrl, pageUrl,
                            value = second)
                        lastRecordedSecond = second
                    }
                }
                delay(1000)
            }
        }
        DisposableEffect(player, stream, videoTrack, audioTrack) {
            val listener = object : Player.Listener {
                override fun onPlaybackStateChanged(playbackState: Int) {
                    if (playbackState == Player.STATE_ENDED) onEnded()
                }
            }
            player.addListener(listener)
            if (videoTrack.isNotBlank() && audioTrack.isNotBlank()) {
                val factory = DefaultMediaSourceFactory(context)
                player.setMediaSource(MergingMediaSource(
                    factory.createMediaSource(MediaItem.fromUri(videoTrack)),
                    factory.createMediaSource(MediaItem.fromUri(audioTrack))
                ))
            } else player.setMediaItem(MediaItem.fromUri(stream))
            player.prepare()
            player.playWhenReady = true
            onDispose { player.removeListener(listener); player.release() }
        }
        AndroidView(modifier = modifier, factory = { ctx ->
            PlayerView(ctx).apply { this.player = player; useController = true }
        }, update = { it.player = player })
    }
}
