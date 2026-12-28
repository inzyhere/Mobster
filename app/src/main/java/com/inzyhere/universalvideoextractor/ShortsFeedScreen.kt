@file:androidx.annotation.OptIn(markerClass = [androidx.media3.common.util.UnstableApi::class])
package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.SystemClock
import android.view.MotionEvent
import android.widget.Toast
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.pager.VerticalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.FavoriteBorder
import androidx.compose.material.icons.outlined.ThumbDown
import androidx.compose.material.icons.outlined.ThumbUp
import androidx.compose.material.icons.outlined.BookmarkBorder
import androidx.compose.material.icons.outlined.Block
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.VolumeOff
import androidx.compose.material.icons.outlined.VolumeUp
import androidx.compose.material.icons.outlined.ClosedCaption
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import android.webkit.WebSettings
import android.webkit.CookieManager
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.HttpDataSource
import androidx.media3.exoplayer.source.MergingMediaSource
import androidx.media3.ui.PlayerView
import coil.compose.AsyncImage
import androidx.compose.runtime.snapshotFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.first
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.async
import kotlinx.coroutines.launch
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner

internal data class ShortFeedVideo(
    val url: String, val title: String, val thumbnail: String,
    val uploader: String, val platform: String, val duration: Int,
    val creatorFollowers: Long = 0L,
    val channelId: String = "",
    val channelUrl: String = "",
    val creatorAvatar: String = "",
    val likeCount: Long = 0L,
    val sourceUrl: String = "",
    val license: String = "",
    val licenseUrl: String = "",
    val width: Int = 0,
    val height: Int = 0,
    val imagePost: NativePost? = null,
    val liveRoom: MobsterNativeLiveApi.Room? = null,
    val externalLive: CommunityLiveEntry.External? = null,
    val liveObservedAt: Long = 0L,
    val language:String = ""
) {
    init { require(listOf(imagePost,liveRoom,externalLive).count { it != null } <= 1) }
    val isClip: Boolean get() = imagePost == null && liveRoom == null && externalLive == null
    val mediaType: String get() = when { imagePost != null -> "image"; liveRoom != null || externalLive != null -> "live"; else -> "video" }
}

private fun formatShortCount(value: Long): String = when {
    value >= 1_000_000_000L -> String.format(java.util.Locale.US, "%.1fB", value / 1_000_000_000.0)
    value >= 1_000_000L -> String.format(java.util.Locale.US, "%.1fM", value / 1_000_000.0)
    value >= 1_000L -> String.format(java.util.Locale.US, "%.1fK", value / 1_000.0)
    else -> value.toString()
}

/**
 * Canonical identity for a Shorts item. Providers often return the same clip
 * with tracking parameters, short links, or alternate YouTube URL forms.
 */
internal fun shortsDedupKey(video: ShortFeedVideo): String {
    video.imagePost?.let { return "image-post:" + it.id }
    video.liveRoom?.let { return communityRoomKey(it) }
    // Reuse canonical media identity for the same external broadcast and VOD.
    MobsterPlaybackRouter.youtubeVideoId(video.url)?.let { return "youtube:$it" }
    if (socialEmbed(video.url) != null) return MobsterFeedIdentity.key(video.url)
    val parsed = runCatching { android.net.Uri.parse(video.url) }.getOrNull()
    val host = parsed?.host?.lowercase()?.removePrefix("www.").orEmpty()
    val path = parsed?.path.orEmpty().trimEnd('/').ifBlank { "/" }.lowercase()
    if (host.isNotBlank() && path != "/") return "$host$path"
    val title = video.title.trim().lowercase().replace(Regex("\\s+"), " ")
    val creator = video.channelId.ifBlank { video.channelUrl }.ifBlank { video.uploader }
        .trim().lowercase()
    return if (title.isNotBlank() && creator.isNotBlank()) "title:$creator:$title"
        else video.url.substringBefore('?').trimEnd('/').lowercase()
}

private fun isShortFeedCandidate(url: String, duration: Int, width: Int = 0, height: Int = 0): Boolean =
    MobsterMediaSurfacePolicy.shortCandidate(url, duration, width, height)

private fun readSafePlaybackHeaders(json: JSONObject?): Map<String, String> {
    if (json == null) return emptyMap()
    val allowed = setOf("user-agent", "referer", "origin", "accept", "accept-language", "cookie")
    val result = linkedMapOf<String, String>()
    val keys = json.keys()
    while (keys.hasNext()) {
        val key = keys.next()
        val value = json.optString(key).trim()
        if (key.lowercase() in allowed && value.isNotBlank() &&
            value.length <= 4096 && !value.contains('\r') && !value.contains('\n')) {
            result[key] = value
        }
    }
    return result
}

internal fun parseExternalSwipeLive(json:JSONObject,observedAt:Long):List<ShortFeedVideo> {
    val rows=json.optJSONArray("videos") ?: return emptyList()
    return (0 until rows.length()).mapNotNull { index ->
        val row=rows.optJSONObject(index) ?: return@mapNotNull null
        val status=row.optString("live_status").lowercase(java.util.Locale.ROOT)
        if(status in setOf("is_upcoming","was_live","post_live","not_live") ||
            (row.opt("is_live")!=true && status!="is_live")) return@mapNotNull null
        val url=row.optString("url")
        val uri=runCatching { java.net.URI(url) }.getOrNull() ?: return@mapNotNull null
        if(uri.scheme!="https" || uri.host.isNullOrBlank() || uri.userInfo!=null) return@mapNotNull null
        val platform=row.optString("platform")
        val provider=platform.trim().lowercase(java.util.Locale.ROOT)
        if(provider !in setOf("youtube","peertube")) return@mapNotNull null
        val stream=mobsterPulseProviderStreamId(provider,row.optString("id"),url) ?: return@mapNotNull null
        val pulse=mobsterPulseStreamId(provider,stream)
        val item=PlayerQueueItem(url=url,title=row.optString("title","Live"),thumbnail=row.optString("thumbnail"),
            uploader=row.optString("uploader"),platform=platform,channelId=row.optString("channel_id"),
            channelUrl=row.optString("channel_url"))
        ShortFeedVideo(url,item.title,item.thumbnail,item.uploader,platform,0,channelId=item.channelId,
            channelUrl=item.channelUrl,externalLive=CommunityLiveEntry.External(item,provider,stream,pulse),
            liveObservedAt=observedAt)
    }.distinctBy(::shortsDedupKey)
}

private fun parseShortDiscoveryVideos(json: JSONObject): List<ShortFeedVideo> {
    val array = json.optJSONArray("videos")
    return buildList {
        if (array != null) for (i in 0 until array.length()) {
            val item = array.optJSONObject(i) ?: continue
            val url = item.optString("url")
            val duration = item.optInt("duration")
            if(item.optBoolean("is_live") || item.optString("live_status") in setOf("is_live","is_upcoming","was_live","post_live")) continue
            if ((url.startsWith("https://") || url.startsWith("http://")) &&
                isShortFeedCandidate(url, duration, item.optInt("width"), item.optInt("height"))) {
                add(ShortFeedVideo(url, item.optString("title", "Short video"),
                    item.optString("thumbnail"), item.optString("uploader"),
                    item.optString("platform", "Video"), duration,
                    item.optLong("channel_follower_count"), item.optString("channel_id"),
                    item.optString("channel_url"), item.optString("creator_avatar"),
                    item.optLong("like_count"), item.optString("source_url"),
                            item.optString("license"), item.optString("license_url"),
                            item.optInt("width"), item.optInt("height"),language=item.optString("language")))
            }
        }
    }
}

private data class ShortsNavigationSnapshot(
    val rows: List<ShortFeedVideo>, val page: Int, val hasMore: Boolean, val anchor: String?,
    val continuation:String="{}"
)
private data class ShortsNativeLanes(val video:NativePage?,val images:NativePage?,val page:Int,val generation:Long)

@Composable
internal fun ShortsFeedScreen(
    modifier: Modifier = Modifier,
    initialVideos: List<ShortFeedVideo> = emptyList(),
    initialIndex: Int = 0,
    onBack: (() -> Unit)? = null,
    navTailClearance: androidx.compose.ui.unit.Dp = 0.dp
) {
    val context = LocalContext.current
    val accountToken by YouTubeAccountSession.accessToken.collectAsState()
    val playbackTuning by MobsterInstantPlaybackEngine.observeTuning(context).collectAsState()
    val playbackGeneration by MobsterSession.sessionGeneration.collectAsState()
    val route = remember { Any() }
    val foregroundRoute by shortsForegroundOwnership.owner.collectAsState()
    val routeOwnsPlayback = foregroundRoute === route
    val playbackCoordinator = remember(context, playbackGeneration) { ShortsPlaybackCoordinator(context, route) }
    DisposableEffect(playbackCoordinator) {
        onDispose { playbackCoordinator.release() }
    }
    val scope = rememberCoroutineScope()
    val navigationCache = LocalMobsterFeedNavigation.current.takeIf { initialVideos.isEmpty() && onBack == null }
    val memorySnapshot = remember(navigationCache, initialVideos) {
        navigationCache?.read("shorts", ShortsNavigationSnapshot::class.java)
    }
    val diskSnapshot = remember(navigationCache, initialVideos) {
        if (memorySnapshot == null) navigationCache?.disk?.read("shorts") else null
    }
    val navigationSnapshot = memorySnapshot ?: diskSnapshot?.let { saved ->
        val rows = saved.rows.filter { isShortFeedCandidate(it.key, it.duration, it.width, it.height) }.map {
            ShortFeedVideo(it.key, it.title, it.artwork, it.creator, it.platform, it.duration,
                width = it.width, height = it.height)
        }
        ShortsNavigationSnapshot(rows, saved.page, true, rows.firstOrNull { it.url == saved.anchor }?.let(::shortsDedupKey))
    }
    var videos by remember(initialVideos) { mutableStateOf(navigationSnapshot?.rows ?: initialVideos.distinctBy(::shortsDedupKey)) }
    var loading by remember(initialVideos) { mutableStateOf(initialVideos.isEmpty() && (navigationSnapshot == null || diskSnapshot?.isStale == true)) }
    var snapshotStale by remember { mutableStateOf(diskSnapshot?.isStale == true) }
    // Ignore stale network completions after a refresh or a newer feed request.
    var requestGeneration by remember { mutableIntStateOf(0) }
    var providerContinuation by remember { mutableStateOf(memorySnapshot?.continuation ?: "{}") }
    var page by remember { mutableIntStateOf(navigationSnapshot?.page ?: 0) }
    var hasMore by remember(initialVideos) { mutableStateOf(navigationSnapshot?.hasMore ?: initialVideos.isEmpty()) }
    var consecutiveEmptyPages by remember { mutableIntStateOf(0) }
    // Prevent the pager threshold and the delayed empty-page retry from
    // requesting the same next page at the same time.
    var retryScheduled by remember { mutableStateOf(false) }
    // Keep the next Shorts batch ready before the viewer reaches the end.
    var initialPagePrefetchStarted by remember { mutableStateOf(false) }
    val selectedUrl = navigationSnapshot?.anchor ?: initialVideos.getOrNull(initialIndex)?.let(::shortsDedupKey)
    val deduplicatedIndex = videos.indexOfFirst { shortsDedupKey(it) == selectedUrl }
    val pager = rememberPagerState(initialPage = deduplicatedIndex.coerceAtLeast(0), pageCount = { videos.size })
    // UI pages are relative to the retained window; decoder ranks are absolute
    // within the current discovery generation.
    var feedBaseIndex by remember(initialVideos) { mutableIntStateOf(0) }
    var memoryPressure by remember { mutableStateOf(false) }
    var speculationAllowed by remember { mutableStateOf(!MobsterInstantPlaybackEngine.speculationPaused()) }
    LaunchedEffect(playbackCoordinator) {
        MobsterInstantPlaybackEngine.speculativePauseUntil.collectLatest { deadline ->
            val remaining = deadline - SystemClock.elapsedRealtime()
            if (remaining > 0L) {
                speculationAllowed = false
                memoryPressure = true
                playbackCoordinator.evictInactiveSources()
                delay(remaining)
            }
            speculationAllowed = true
        }
    }
    val snapshotOwner = remember(navigationCache, playbackGeneration) { MobsterFeedOwner.capture() }
    fun clipSnapshot(limit:Int, includeNative:Boolean = false):FeedSnapshotSelection<ShortFeedVideo> =
        selectFeedSnapshot(videos,pager.settledPage,limit) { row ->
            val native = includeNative && snapshotOwner.native != null && snapshotOwner.matchesCurrent() &&
                playbackGeneration == MobsterSession.sessionGeneration.value && MobsterCommunityMedia.isReference(row.url)
            row.takeIf { it.isClip && (MobsterFeedRestore.publicPage(it.url) || native) }?.copy(
                thumbnail=MobsterFeedRestore.publicArtwork(row.thumbnail),
                creatorAvatar="",sourceUrl="",channelUrl="",licenseUrl="")
        }
    DisposableEffect(navigationCache,initialVideos) {
        onDispose {
            if(!loading && !snapshotStale && videos.isNotEmpty()) {
                val saved=clipSnapshot(MobsterFeedRestore.MAX_ROWS, includeNative = true)
                if(saved.rows.isNotEmpty()) navigationCache?.write("shorts",
                    ShortsNavigationSnapshot(saved.rows,page,hasMore,saved.anchor?.let(::shortsDedupKey),
                        MobsterWarmFeedContinuation.bounded(providerContinuation)))
            }
        }
    }
    MobsterFeedCheckpoint("shorts",navigationCache!=null) {
        if(!loading && videos.isNotEmpty()) {
            val saved=clipSnapshot(navigationCache?.disk?.maxRows ?: MobsterFeedDiskStore.MAX_ROWS)
            if(saved.rows.isNotEmpty()) navigationCache?.disk?.write("shorts",MobsterFeedDiskStore.Snapshot(
                saved.rows.map { row -> MobsterFeedDiskStore.Row(row.url,row.title,row.uploader,row.platform,
                    row.thumbnail,row.duration,row.width,row.height) },saved.anchor?.url,0,page,snapshotStale))
        }
    }
    val musicActive by MobsterPlaybackService.musicSessionActive.collectAsState()
    val musicYielded by MobsterPlaybackService.musicSuspendedForShorts.collectAsState()
    val musicBlocksShorts = musicActive && !musicYielded
    LaunchedEffect(playbackCoordinator, VideoPresentation.active, musicBlocksShorts, routeOwnsPlayback) {
        if (VideoPresentation.active || musicBlocksShorts || !routeOwnsPlayback) playbackCoordinator.pause()
    }
    val lifecycleOwner = LocalLifecycleOwner.current
    var screenResumed by remember(lifecycleOwner) {
        mutableStateOf(lifecycleOwner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED))
    }
    DisposableEffect(lifecycleOwner, playbackCoordinator, route) {
        // Stop Home video only; preserve active music.
        if (screenResumed) {
            shortsForegroundOwnership.enter(route)
            playbackCoordinator.enter()
            if (!VideoPresentation.active) MobsterPlaybackService.stopForSurfaceChange()
        }
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_RESUME -> {
                    if (!screenResumed && !VideoPresentation.active) MobsterPlaybackService.stopForSurfaceChange()
                    screenResumed = true
                    shortsForegroundOwnership.enter(route)
                    playbackCoordinator.enter()
                }
                Lifecycle.Event.ON_PAUSE, Lifecycle.Event.ON_STOP -> {
                    screenResumed = false
                    playbackCoordinator.leave()
                    shortsForegroundOwnership.leave(route)
                }
                else -> Unit
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose {
            lifecycleOwner.lifecycle.removeObserver(observer)
            playbackCoordinator.leave()
            shortsForegroundOwnership.leave(route)
        }
    }
    var error by remember { mutableStateOf("") }
    var downloadTarget by remember { mutableStateOf<ShortFeedVideo?>(null) }
    var lastPage by remember { mutableIntStateOf(-1) }

    val nativeAccount by MobsterSession.accountId.collectAsState()
    val nativeSessionGeneration by MobsterSession.sessionGeneration.collectAsState()
    val retiredPages = remember(nativeAccount, requestGeneration, initialVideos) { RetiredFeedIdentities() }
    val adaptiveRevision=rememberAdaptiveRankingRevision(screenResumed && initialVideos.isEmpty() && onBack==null,nativeAccount)
    val adaptiveSubscriptions by MobsterExternalSubscriptions.state.collectAsState()
    val warmLanes=remember(navigationCache,nativeAccount,nativeSessionGeneration) {
        if(nativeAccount==null || memorySnapshot==null) null else
            navigationCache?.read("shorts-native-lanes",ShortsNativeLanes::class.java,60_000)?.takeIf {
                it.page==memorySnapshot.page && it.generation==nativeSessionGeneration
            }
    }
    var nativeCursor by remember(nativeAccount,nativeSessionGeneration) { mutableStateOf(warmLanes?.video) }
    var imageCursor by remember(nativeAccount,nativeSessionGeneration) { mutableStateOf(warmLanes?.images) }
    var liveCursor by remember(nativeAccount,nativeSessionGeneration) { mutableStateOf<MobsterNativeLiveApi.Page?>(null) }
    var imageExhausted by remember(nativeAccount,nativeSessionGeneration) { mutableStateOf(warmLanes?.images?.let { it.cursor==null }==true) }
    var liveExhausted by remember(nativeAccount,nativeSessionGeneration) { mutableStateOf(false) }

    suspend fun load(nextPage: Int, append: Boolean) {
        if (loading && append) return
        val requestId = if (append) requestGeneration else ++requestGeneration
        val requestOwner = MobsterFeedOwner.capture()
        val nativeGeneration=MobsterSession.sessionGeneration.value
        fun currentRequest(): Boolean = requestId == requestGeneration && requestOwner.matchesCurrent() &&
            MobsterSession.sessionGeneration.value==nativeGeneration
        if (!append) {
            providerContinuation = "{}"
            consecutiveEmptyPages = 0
            retryScheduled = false
            initialPagePrefetchStarted = false
            nativeCursor = null
            imageCursor = null
            navigationCache?.clearMemory("shorts-native-lanes")
            liveCursor = null
            imageExhausted = false
            liveExhausted = false
        }
        var retryPage: Int? = null
        // Claim the single in-flight slot before the first suspension (cache IO).
        // Previously two callers could both pass the loading check while reading
        // cache, then launch duplicate network searches for the same page.
        loading = true
        error = ""
        val metricStart = MobsterFeedMetrics.now()
        val metricSurface = MobsterFeedMetrics.Surface.SHORTS
        val laneState = providerContinuation
        var nativeSeedJob: kotlinx.coroutines.Job? = null
        var nativeSeeded = false
        var imageRequest: kotlinx.coroutines.Deferred<NativePage?>? = null
        var liveRequest: kotlinx.coroutines.Deferred<MobsterNativeLiveApi.Page?>? = null
        try {
            val prefs = requestOwner.preferences(context, "mobster_shorts")
            val cacheKey = "shorts_page_v2_$nextPage"
            run {
                val cached = if (append) null else withContext(Dispatchers.IO) { MobsterDiscoveryPageCache.readPage(prefs,cacheKey) }
                if (!currentRequest()) return
                if (cached != null) runCatching {
                    val cachedJson = JSONObject(cached.payload)
                    // Stale-while-revalidate: show the last known Shorts page immediately,
                    // then refresh it in the background instead of a blank loading screen.
                    if (cachedJson.optBoolean("ok")) {
                        val restored = parseShortDiscoveryVideos(cachedJson)
                        if (restored.isNotEmpty()) {
                            snapshotStale = cached.isStale
                            if (!append && feedBaseIndex != 0) {
                                playbackCoordinator.resetFeed()
                                feedBaseIndex = 0
                                lastPage = -1
                            }
                            videos = (if (append) videos + restored else restored).distinctBy(::shortsDedupKey)
                            page = nextPage
                            hasMore = cachedJson.optBoolean("has_more", true)
                        }
                    }
                }.onFailure { android.util.Log.w("MobsterShorts", "Ignoring invalid Shorts cache", it) }
            }
            if (!currentRequest()) return
            val previous = nativeCursor.takeIf { append }
            val rootNative = requestOwner.native?.takeIf { initialVideos.isEmpty() && onBack==null }
            val videoDisk=rootNative?.let { MobsterNativeFeedRepository(context,it,nativeGeneration,"shorts") }
            val imageDisk=rootNative?.let { MobsterNativeFeedRepository(context,it,nativeGeneration,"shorts-images") }
            val blockedNative=rootNative?.let(MobsterNativeFeedDiskCache::blocked).orEmpty()
            fun asCachedClips(posts:List<NativePost>)=posts.filter {
                it.reference !in blockedNative && it.isKnownShort &&
                    !isCreatorSuppressed(FeedEngagement.hiddenCreators(context),"Mobster",it.creator,it.creatorId)
            }.map { ShortFeedVideo(it.reference,it.title,"",it.creator,"Mobster",it.duration,
                channelId=it.creatorId,likeCount=it.row.optLong("likeCount")) }
            fun asCachedImages(posts:List<NativePost>)=posts.filter {
                it.reference !in blockedNative && it.kind=="image" && !it.row.optBoolean("notInterested") &&
                    !isCreatorSuppressed(FeedEngagement.hiddenCreators(context),"Mobster",it.creator,it.creatorId)
            }.map { ShortFeedVideo(it.reference,it.title,"",it.creator,"Mobster",0,channelId=it.creatorId,
                likeCount=it.row.optLong("likeCount"),imagePost=it) }
            val cachedClips=if(!append) try { asCachedClips(videoDisk?.read().orEmpty()) }
                catch(c:kotlinx.coroutines.CancellationException) { throw c } catch(_:Exception) { emptyList() } else emptyList()
            val cachedImages=if(!append) try { asCachedImages(imageDisk?.read().orEmpty()) }
                catch(c:kotlinx.coroutines.CancellationException) { throw c } catch(_:Exception) { emptyList() } else emptyList()
            if(!currentRequest()) return
            if(!append && (cachedClips.isNotEmpty() || cachedImages.isNotEmpty()) &&
                videos.none { MobsterCommunityMedia.isReference(it.url) }) {
                videos=MobsterFeedIdentity.merge(videos,cachedClips+cachedImages,::shortsDedupKey)
                snapshotStale=true
            }
            val nativeRequest = requestOwner.native?.takeIf {
                initialVideos.isEmpty() && (previous == null || previous.cursor != null)
            }?.let { owner ->
                scope.async {
                    try { kotlinx.coroutines.withTimeoutOrNull(4500) { nativePage(owner, "shorts", previous) } }
                    catch (cancelled: kotlinx.coroutines.CancellationException) { throw cancelled }
                    catch(failure:AccountError) {
                        if(currentRequest() && failure.code=="invalid_feed_session") nativeCursor=null
                        null
                    }
                    catch (_: Exception) { null }
                }
            }
            fun nativeClips(native: NativePage?): List<ShortFeedVideo> = native?.posts.orEmpty()
                .filter { it.isKnownShort &&
                    !isCreatorSuppressed(FeedEngagement.hiddenCreators(context), "Mobster", it.creator, it.creatorId) }
                .map { ShortFeedVideo(it.reference, it.title, "", it.creator, "Mobster", it.duration,
                    channelId = it.creatorId, likeCount = it.row.optLong("likeCount")) }
            // A ready native first page must not wait on the slower external
            // discovery, image and live lanes. Preserve this visible prefix.
            if (!append && videos.isEmpty() && nativeRequest != null) {
                nativeSeedJob = scope.launch {
                    val ready = nativeClips(nativeRequest.await()).distinctBy(::shortsDedupKey)
                    if (currentRequest() && screenResumed && videos.isEmpty() && ready.isNotEmpty()) {
                        if (feedBaseIndex != 0) {
                            playbackCoordinator.resetFeed()
                            feedBaseIndex = 0
                            lastPage = -1
                        }
                        videos = ready
                        nativeSeeded = true
                    }
                }
            }
            // Independent bounded candidate lanes; no new user-facing feed.
            val mixedOwner = requestOwner.native.takeIf { initialVideos.isEmpty() && onBack == null }
            if (mixedOwner != null) {
                val images = imageCursor
                if (!imageExhausted) imageRequest = scope.async {
                    try { kotlinx.coroutines.withTimeoutOrNull(2500) { nativePage(mixedOwner,"home",images) } }
                    catch (cancelled:kotlinx.coroutines.CancellationException) { throw cancelled }
                    catch(failure:AccountError) {
                        if(currentRequest() && failure.code=="invalid_feed_session") { imageCursor=null; imageExhausted=false }
                        null
                    }
                    catch (_:Exception) { null }
                }
                val rooms = liveCursor?.next
                if (!liveExhausted && MobsterLivePlayback.configured) liveRequest = scope.async {
                    try { kotlinx.coroutines.withTimeoutOrNull(2500) { MobsterNativeLiveApi.page(mixedOwner,rooms) } }
                    catch (cancelled:kotlinx.coroutines.CancellationException) { throw cancelled }
                    catch (_:Exception) { null }
                }
            }
            val raw = withContext(Dispatchers.IO) {
                ensureVidzapPython(context)
                scope.launch(Dispatchers.IO) {
                    runCatching { MobsterApi.refreshFollowingRecommendations(context) }
                        .onFailure { android.util.Log.w("MobsterShorts", "Following-based recommendations unavailable; using local ranking", it) }
                }
                if (FeedEngagement.hasPendingCloudRevocation(context)) {
                    scope.launch(Dispatchers.IO) {
                        runCatching { MobsterApi.retryCloudLearningRevocation(context) }
                            .onFailure { android.util.Log.w("MobsterShorts", "Pending cloud revocation retry failed", it) }
                    }
                } else if (FeedEngagement.shouldRefreshCloudSyncConsent(context)) {
                    scope.launch(Dispatchers.IO) {
                        runCatching { MobsterApi.refreshCloudLearningConsent(context) }
                            .onFailure { android.util.Log.w("MobsterShorts", "Optional consent refresh unavailable; continuing locally", it) }
                    }
                } else if (FeedEngagement.cloudLearningSyncEnabled(context) &&
                    FeedEngagement.shouldAttemptCloudModelSync(context)) {
                    scope.launch(Dispatchers.IO) {
                        runCatching { MobsterApi.syncRecommendationModel(context) }
                            .onFailure { android.util.Log.w("MobsterShorts", "Optional recommendation sync unavailable; continuing locally", it) }
                    }
                }
                // Do not wait for remote engagement delivery before returning
                // Shorts candidates. Local ranking is available immediately.
                scope.launch(Dispatchers.IO) {
                    runCatching { MobsterCloudInteractions.awaitEngagementEvents() }
                        .onFailure { android.util.Log.w("MobsterShorts", "Engagement sync delayed; loading Shorts locally", it) }
                }
                val profile = FeedEngagement.profile(context)
                FeedEngagement.addSeenCandidates(profile, videos.map { it.url })
                Python.getInstance().getModule("feed_bridge")
                    .callAttr("search_videos", "", 12, nextPage,
                        profile.toString(), "shorts", laneState).toString()
            }
            if (!currentRequest()) return
            val native = nativeRequest?.await()
            if (!currentRequest()) return
            if (native != null) nativeCursor = native
            nativeSeedJob?.join()
            if (!currentRequest()) return
            val clips = if(native==null) cachedClips else nativeClips(native)
            val imagePage = imageRequest?.await()
            val livePage = liveRequest?.await()
            if (!currentRequest()) return
            if (imagePage != null) { imageCursor=imagePage; imageExhausted=imagePage.cursor==null }
            if (livePage != null) { liveCursor=livePage; liveExhausted=livePage.next==null }
            val hidden=FeedEngagement.hiddenCreators(context)
            val imageRows=if(imagePage==null) cachedImages else imagePage.posts.filter { it.kind=="image" && !it.row.optBoolean("notInterested") &&
                !isCreatorSuppressed(hidden,"Mobster",it.creator,it.creatorId) }.map {
                ShortFeedVideo(it.reference,it.title,"",it.creator,"Mobster",0,channelId=it.creatorId,
                    likeCount=it.row.optLong("likeCount"),imagePost=it)
            }
            val liveRows=livePage?.rooms.orEmpty().filter {
                it.viewerAccess && it.status(SystemClock.elapsedRealtime(),java.time.Instant.now())=="Live at last check" &&
                    !isCreatorSuppressed(hidden,"Mobster",it.creator,it.creatorId)
            }.take(2).map {
                ShortFeedVideo(communityRoomKey(it),it.title,"",it.creator,"Mobster",0,channelId=it.creatorId,liveRoom=it)
            }
            val json = JSONObject(raw)
            val externalLiveRows=if(initialVideos.isEmpty() && onBack==null && json.optBoolean("ok"))
                parseExternalSwipeLive(json,SystemClock.elapsedRealtime()) else emptyList()
            json.optJSONObject("providerContinuation")?.let { providerContinuation = it.toString() }
            json.remove("providerContinuation")
            if (!json.optBoolean("ok")) MobsterFeedMetrics.record(metricSurface, MobsterFeedMetrics.Metric.PAGE_ERROR, 1)
            json.optJSONObject("adaptive_ranker")?.let { model ->
                FeedEngagement.saveAdaptiveRankerModel(context, model)
                if (FeedEngagement.cloudLearningSyncEnabled(context)) {
                    scope.launch(Dispatchers.IO) {
                        runCatching { if (requestOwner.matchesCurrent()) MobsterApi.publishRecommendationModelIfPromoted(context, model) }
                            .onFailure { android.util.Log.w("MobsterShorts", "Optional recommendation upload failed", it) }
                    }
                }
            }
            if (!json.optBoolean("ok") && clips.isEmpty() && imageRows.isEmpty() && liveRows.isEmpty()) {
                // A populated feed should keep searching past sparse/duplicate
                // provider pages. Only stop initial discovery after repeated
                // failures when there is nothing to show the user.
                if (consecutiveEmptyPages < 3) {
                    consecutiveEmptyPages += 1
                    retryPage = nextPage + 1
                    hasMore = true
                    error = if (videos.isEmpty()) "Searching more short-video sources…" else ""
                } else {
                    hasMore = false
                    if (videos.isEmpty()) error = json.optString("error", "Short videos are temporarily unavailable.")
                }
            } else {
                val batch = (if (json.optBoolean("ok")) parseShortDiscoveryVideos(json) else emptyList()) +
                    clips + imageRows + liveRows + externalLiveRows
                val incoming = if (clips.isEmpty() && imageRows.isEmpty() && liveRows.isEmpty() && externalLiveRows.isEmpty()) batch else {
                    val pool = batch.associateBy { it.url }
                    rankMixedPage(context, batch.map {
                        FeedCandidate(it.url, it.title, it.uploader, it.platform, it.channelId, it.duration, 0, it.likeCount,
                            mediaType=it.mediaType,channelUrl=it.channelUrl,language=it.language.ifBlank { it.imagePost?.row?.optString("language").orEmpty() })
                    }, "shorts").mapNotNull(pool::get)
                }
                if (!currentRequest()) return
                // A failed refresh must not discard a valid cached feed.
                val eligible = if (append) incoming.filterNot { shortsDedupKey(it) in retiredPages } else incoming
                val merged = MobsterFeedIdentity.merge(if (append || nativeSeeded || eligible.isEmpty()) videos else emptyList(),
                    eligible, ::shortsDedupKey)
                val enrichmentToken = accountToken
                val youtubeItems = incoming.filter { it.platform.contains("youtube", true) }
                if (enrichmentToken != null && youtubeItems.isNotEmpty()) {
                    scope.launch {
                        try {
                            val counts = YouTubeAccountClient.loadLikeCounts(enrichmentToken, youtubeItems.map { it.url })
                            val subscribers = YouTubeAccountClient.loadSubscriberCounts(enrichmentToken, youtubeItems.map { it.channelId })
                            if (currentRequest() && accountToken == enrichmentToken) {
                                val keys = youtubeItems.mapTo(HashSet(), ::shortsDedupKey)
                                videos = videos.map { item ->
                                    if (shortsDedupKey(item) in keys) item.copy(
                                        likeCount = counts[YouTubeAccountClient.videoIdFromUrl(item.url)] ?: item.likeCount,
                                        creatorFollowers = subscribers[item.channelId] ?: item.creatorFollowers)
                                    else item
                                }
                            }
                        } catch (e: kotlinx.coroutines.CancellationException) { throw e }
                        catch (_: Exception) { /* Optional enrichment cannot block page delivery. */ }
                    }
                }
                val addedCount = if (append) (merged.size - videos.size).coerceAtLeast(0) else incoming.size
                MobsterFeedMetrics.page(metricSurface, append, metricStart, addedCount)
                MobsterFeedMetrics.heap(metricSurface)
                val canRotateDiscovery = json.optBoolean("has_more", false) || native?.cursor != null ||
                    imagePage?.cursor != null || livePage?.next != null ||
                    (rootNative!=null && ((previous!=null && nativeCursor==null) ||
                        (imageRequest!=null && imageCursor==null && !imageExhausted)))
                if (addedCount <= 0 && (canRotateDiscovery || videos.isEmpty()) &&
                    consecutiveEmptyPages < 3) {
                    // An exhausted/duplicate Shorts lane is not the end of the feed.
                    // Advance through the next topic/offset lanes automatically.
                    consecutiveEmptyPages += 1
                    retryPage = nextPage + 1
                    hasMore = true
                    error = if (videos.isEmpty()) "Finding more short videos…" else ""
                } else {
                    if (addedCount > 0) consecutiveEmptyPages = 0
                    if (!append && eligible.isNotEmpty() && feedBaseIndex != 0) {
                        playbackCoordinator.resetFeed()
                        feedBaseIndex = 0
                        lastPage = -1
                    }
                    videos = merged
                    page = nextPage
                    hasMore = canRotateDiscovery && (
                        addedCount > 0 || consecutiveEmptyPages < 3
                    )
                    if (addedCount > 0 && (json.optBoolean("ok") || native!=null || imagePage!=null || livePage!=null)) snapshotStale = false
                    val durableItems = JSONArray().apply {
                        merged.asReversed().asSequence().filter { it.isClip && MobsterFeedRestore.publicPage(it.url) }
                            .take(64).toList().asReversed().forEach { item ->
                            put(JSONObject().put("url", item.url).put("title", item.title)
                                .put("thumbnail", item.thumbnail).put("uploader", item.uploader)
                                .put("platform", item.platform).put("duration", item.duration)
                                .put("width", item.width).put("height", item.height)
                                .put("channel_follower_count", item.creatorFollowers).put("channel_id", item.channelId)
                                .put("channel_url", item.channelUrl).put("creator_avatar", item.creatorAvatar)
                                .put("source_url", item.sourceUrl).put("license", item.license)
                                .put("license_url", item.licenseUrl)
                                .put("like_count", item.likeCount))
                        }
                    }
                    prefs.edit().putInt("last_page", nextPage)
                        .putString("shorts_items", MobsterDiscoveryPageCache.safeRows(durableItems).toString()).apply()
                    MobsterDiscoveryPageCache.write(prefs,cacheKey,"shorts_page_",json)
                    if (videos.isEmpty()) error = "No short videos are available right now. Pull to refresh."
                    if (addedCount <= 0 && canRotateDiscovery &&
                        consecutiveEmptyPages >= 3) {
                        hasMore = false
                        error = "Shorts sources are temporarily returning no new videos. Pull to retry."
                    }
                }
            }
            try {
                val visibleNative=videos.getOrNull(lastPage)?.url?.takeIf(MobsterCommunityMedia::isReference)
                    ?.substringAfterLast('/')
                if(native!=null) videoDisk?.save(native.posts,previous!=null,visibleNative) { currentRequest() }
                if(imagePage!=null) imageDisk?.save(imagePage.posts,append,visibleNative) { currentRequest() }
            } catch(c:kotlinx.coroutines.CancellationException) { throw c }
            catch(_:Exception) { /* No disk error can block playback. */ }
            if(!currentRequest()) return
            if(rootNative!=null && (native!=null || imagePage!=null))
                navigationCache?.write("shorts-native-lanes",ShortsNativeLanes(
                    nativeCursor?.copy(posts=emptyList()),imageCursor?.copy(posts=emptyList()),page,nativeGeneration))
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            MobsterFeedMetrics.record(metricSurface, MobsterFeedMetrics.Metric.PAGE_CANCELLED, 1)
            throw cancelled
        } catch (t: Throwable) {
            MobsterFeedMetrics.record(metricSurface, MobsterFeedMetrics.Metric.PAGE_ERROR, 1)
            if (currentRequest()) {
                if (videos.isEmpty()) {
                    error = "Shorts unavailable. Try again."
                }
                if (isTransientDiscoveryFailure(t) &&
                    consecutiveEmptyPages < 3
                ) {
                    consecutiveEmptyPages += 1
                    retryPage = nextPage
                    hasMore = true
                } else {
                    hasMore = false
                }
            }
            android.util.Log.e("MobsterShorts", "Short feed failed type=${t.javaClass.simpleName}")
        } finally {
            nativeSeedJob?.cancel()
            imageRequest?.cancel()
            liveRequest?.cancel()
            if (currentRequest()) {
                loading = false
                retryPage?.let { followingPage ->
                    retryScheduled = true
                    scope.launch {
                        // Back off on repeated empty pages instead of hammering
                        // public indexes, while keeping a populated feed endless.
                        val backoffMs = (350L * (1L shl consecutiveEmptyPages.coerceIn(0, 4)))
                            .coerceAtMost(5_000L)
                        delay(backoffMs)
                        if (currentRequest()) {
                            retryScheduled = false
                            if (!loading && screenResumed) load(followingPage, true)
                            else if (!loading) {
                                page = followingPage - 1
                                initialPagePrefetchStarted = false
                            }
                        }
                    }
                }
            }
        }
    }

    var diskRefreshPending by remember { mutableStateOf(diskSnapshot?.isStale == true) }
    LaunchedEffect(screenResumed, initialVideos) {
        if (!screenResumed || initialVideos.isNotEmpty()) return@LaunchedEffect
        if (diskRefreshPending) {
            diskRefreshPending = false
            loading = false
            val next = ((diskSnapshot?.page ?: 0) + 1).coerceAtMost(MobsterFeedDiskStore.MAX_PAGE)
            load(next, append = videos.isNotEmpty())
            return@LaunchedEffect
        }
        if (videos.isNotEmpty()) return@LaunchedEffect
        val prefs = MobsterFeedOwner.capture().preferences(context, "mobster_shorts")
        // A fresh activity/resume starts a new discovery lane instead of
        // replaying the same persisted 8–20 items from the previous session.
        val freshPage = (prefs.getInt("refresh_seed", -1) + 1).coerceIn(0, MobsterFeedDiskStore.MAX_PAGE)
        prefs.edit().putInt("refresh_seed", freshPage).apply()
        requestGeneration += 1
        playbackCoordinator.resetFeed()
        feedBaseIndex = 0
        videos = emptyList()
        page = freshPage
        hasMore = true
        consecutiveEmptyPages = 0
        lastPage = -1
        error = "Finding fresh Shorts across platforms…"
        loading = false
        // A zero-page pager cannot be scrolled; the first real item starts at zero.
        load(freshPage, false)
    }
    MobsterArtworkLookahead(screenResumed, requestGeneration, 360, 640) {
        MobsterArtworkBudget.upcoming(pager.currentPage, videos.size, 2)
            .mapNotNull { videos.getOrNull(it)?.thumbnail }
    }
    LaunchedEffect(pager, initialVideos) {
        if (initialVideos.isNotEmpty()) return@LaunchedEffect
        snapshotFlow {
            if (screenResumed && !loading && !retryScheduled && hasMore && videos.isNotEmpty() &&
                (!initialPagePrefetchStarted || MobsterFeedLookahead.needsPage(
                    videos.size, pager.currentPage, maxOf(MobsterFeedLookahead.SHORTS, playbackTuning.preloadDepth + 1))))
                requestGeneration to (page + 1) else null
        }.filterNotNull().distinctUntilChanged().collect { (generation, next) ->
            if (generation == requestGeneration && screenResumed && !loading && !retryScheduled) {
                initialPagePrefetchStarted = true
                load(next, true)
            }
        }
    }
    LaunchedEffect(pager.currentPage, videos.size, hasMore, loading, retryScheduled) {
        val current = videos.getOrNull(pager.currentPage)
        if (current != null && lastPage != pager.currentPage) {
            if (lastPage >= 0) videos.getOrNull(lastPage)?.takeIf { it.isClip && !ShortsEntrypointPolicy.localUri(it.url) && !FeedEngagement.wasWatched(context,it.url) }?.let { previous ->
                FeedEngagement.record(context, "swipe_away", previous.url, previous.title,
                    previous.uploader, previous.platform, duration = previous.duration.toLong(),
                    surface = "shorts", position = feedBaseIndex + lastPage, thumbnail = previous.thumbnail)
            }
            if (!ShortsEntrypointPolicy.localUri(current.url) && (current.isClip || current.imagePost != null)) FeedEngagement.record(context, "impression", current.url, current.title,
                current.uploader, current.platform, duration = current.duration.toLong(),
                surface = "shorts", position = feedBaseIndex + pager.currentPage, thumbnail = current.thumbnail)
            lastPage = pager.currentPage
        }
     }

    // Reuse the existing ranking bridge; don't reset the pager or its player.
    // Keep the exposed history and the current preload window unchanged.
    val exposedPages=remember(nativeAccount,requestGeneration,initialVideos) { linkedSetOf<String>() }
    LaunchedEffect(pager,nativeAccount,requestGeneration,initialVideos) {
        snapshotFlow { listOfNotNull(videos.getOrNull(pager.currentPage)?.url,
            videos.getOrNull(pager.settledPage)?.url) }.collect { exposedPages.addAll(it) }
    }
    // Compact only the settled endless Discover pager, never an explicit search
    // result queue. No suspend between validating the anchor and moving it.
    LaunchedEffect(pager, nativeAccount, requestGeneration, initialVideos, onBack) {
        if (initialVideos.isNotEmpty() || onBack != null) return@LaunchedEffect
        fun removablePrefix(): Int {
            if (!screenResumed || loading || retryScheduled) return 0
            return retiredPagerPrefixCount(videos.size, pager.currentPage, pager.settledPage,
                pager.targetPage, pager.isScrollInProgress, memoryPressure)
        }
        snapshotFlow { removablePrefix() }.distinctUntilChanged().collect { proposed ->
            val count = minOf(proposed, removablePrefix())
            if (count <= 0) return@collect
            val anchor = pager.currentPage
            val offset = pager.currentPageOffsetFraction
            val removed = videos.take(count)
            removed.forEach { retiredPages.retire(shortsDedupKey(it)) }
            exposedPages.removeAll(removed.map { it.url }.toSet())
            lastPage = if (lastPage >= count) lastPage - count else -1
            feedBaseIndex += count
            videos = videos.drop(count)
            // Compose remeasures at the same keyed item in the smaller list.
            // The absolute playback index remains feedBaseIndex + relative page.
            pager.requestScrollToPage(anchor - count, offset)
            memoryPressure = false
        }
    }
    LaunchedEffect(adaptiveRevision,adaptiveSubscriptions,nativeAccount,requestGeneration,loading,screenResumed) {
        if(!screenResumed || loading || initialVideos.isNotEmpty() || onBack!=null || videos.size<3) return@LaunchedEffect
        val owner=MobsterFeedOwner.capture()
        val generation=requestGeneration
        snapshotFlow { pager.isScrollInProgress }.first { !it }
        if(!owner.matchesCurrent() || requestGeneration!=generation || loading) return@LaunchedEffect
        val snapshot=videos
        val keys=snapshot.map { it.url }
        val observed=exposedPages+listOfNotNull(snapshot.getOrNull(pager.currentPage)?.url,
            snapshot.getOrNull(pager.settledPage)?.url)
        val prefix=protectedFeedPrefix(keys,observed,playbackTuning.preloadDepth)
        val window=keys.drop(prefix.size)
        if(window.isEmpty()) return@LaunchedEffect
        val byKey=snapshot.associateBy { it.url }
        val ordered=rankMixedPage(context,window.mapNotNull(byKey::get).map {
            FeedCandidate(it.url,it.title,it.uploader,it.platform,it.channelId,it.duration,0,it.likeCount,
                mediaType=it.mediaType,channelUrl=it.channelUrl,
                following=it.imagePost?.row?.optBoolean("following")==true,
                language=it.language.ifBlank { it.imagePost?.row?.optString("language").orEmpty() })
        },"shorts",maxRanked=120)
        snapshotFlow { pager.isScrollInProgress }.first { !it }
        if(!owner.matchesCurrent() || requestGeneration!=generation || videos!=snapshot || loading) return@LaunchedEffect
        val latest=exposedPages+listOfNotNull(snapshot.getOrNull(pager.currentPage)?.url,
            snapshot.getOrNull(pager.settledPage)?.url)
        val protected=protectedFeedPrefix(keys,latest,playbackTuning.preloadDepth)
        val updated=applyAdaptiveFeedOrder(keys,protected,window,ordered).mapNotNull(byKey::get)
        if(updated!=videos) videos=updated
    }

    val selectedMixed = videos.getOrNull(pager.settledPage)
    val selectedYouTube = selectedMixed?.url?.let { officialYouTubeId(it) } != null
    DisposableEffect(selectedMixed?.url,selectedMixed?.isClip,selectedYouTube) {
        if (selectedMixed?.isClip == false || selectedYouTube) playbackCoordinator.resetFeed()
        onDispose { }
    }
    Box(modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
        if (videos.isEmpty() && loading) {
            Column(Modifier.fillMaxSize().padding(MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                repeat(2) {
                    Box(Modifier.fillMaxWidth().weight(1f).background(MaterialTheme.colorScheme.surfaceVariant, RoundedCornerShape(MobsterCorners.card))) {
                        Column(Modifier.align(Alignment.BottomStart).padding(18.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Box(Modifier.fillMaxWidth(.72f).height(13.dp).background(MaterialTheme.colorScheme.onSurface.copy(alpha = .16f), RoundedCornerShape(8.dp)))
                            Box(Modifier.fillMaxWidth(.42f).height(10.dp).background(MaterialTheme.colorScheme.onSurface.copy(alpha = .16f), RoundedCornerShape(8.dp)))
                        }
                    }
                }
            }
        } else if (videos.isNotEmpty()) {
            VerticalPager(
                state = pager,
                modifier = Modifier.fillMaxSize(),
                beyondViewportPageCount = playbackTuning.preloadDepth,
                userScrollEnabled = true,
                key = { index -> videos.getOrNull(index)?.let(::shortsDedupKey) ?: "short-page-$index" }
            ) { index ->
                val video = videos.getOrNull(index) ?: return@VerticalPager
                val absoluteIndex = feedBaseIndex + index
                val active = index == pager.settledPage && screenResumed && routeOwnsPlayback && !musicBlocksShorts && !VideoPresentation.active
                if (!video.isClip) {
                    // Mixed image/live pages retain a safe content inset until their own overlay contracts are available.
                    Box(Modifier.fillMaxSize().padding(bottom = navTailClearance)) {
                    val owner=nativeAccount
                    if (active && video.externalLive!=null) {
                        val fresh=remember(video.url,video.liveObservedAt) {
                            SystemClock.elapsedRealtime()-video.liveObservedAt in 0L..120_000L
                        }
                        if(fresh) CommunityExternalLivePlayer(video.externalLive)
                        else Box(Modifier.fillMaxSize().background(Color.Black),contentAlignment=Alignment.Center) {
                            Text("Live status expired. Swipe to continue.",color=Color.White)
                        }
                    } else if (active && owner!=null) {
                        video.imagePost?.let { post ->
                            LaunchedEffect(owner,post.id,absoluteIndex) {
                                val evidenceOwner=MobsterFeedOwner.capture()
                                val meter=StaticPostEvidence()
                                while(evidenceOwner.matchesCurrent()) {
                                    val seconds=meter.sample(SystemClock.elapsedRealtime(),
                                        post.id.takeUnless { pager.isScrollInProgress })
                                    if(seconds!=null) {
                                        FeedEngagement.record(context,"image_view_duration",
                                            post.reference,post.title,post.creator,"Mobster",value=seconds,
                                            surface="shorts",position=absoluteIndex,mediaType="image")
                                        scope.launch { post.reportStaticView(owner,"shorts",seconds,absoluteIndex) }
                                    }
                                    delay(1000)
                                }
                            }
                            NativePostCard(owner,post,immersiveImage=true,recommendationSurface="shorts") { all ->
                                playbackCoordinator.resetFeed()
                                videos=videos.filterNot { it.url==video.url || (all && it.channelId==video.channelId && it.platform=="Mobster") }
                                lastPage=-1
                            }
                        }
                        video.liveRoom?.let { room ->
                            MobsterProtectedLivePlayer(owner,room,Modifier.fillMaxSize(),immersive=true)
                        }
                    } else Box(Modifier.fillMaxSize().background(Color.Black),contentAlignment=Alignment.Center) {
                        Text(video.title,color=Color.White,modifier=Modifier.padding(24.dp))
                    }
                    }
                    return@VerticalPager
                }
                val shouldPrepare = selectedMixed?.isClip != false && !selectedYouTube && screenResumed && routeOwnsPlayback && (index == pager.settledPage ||
                    (speculationAllowed && index >= pager.currentPage && index <= pager.currentPage + playbackTuning.preloadDepth))
                val providerPage = officialYouTubeId(video.url) != null
                ShortVideoPage(
                    video = video,
                    index = absoluteIndex,
                    playbackCoordinator = playbackCoordinator,
                    isActive = active && (!providerPage || !pager.isScrollInProgress),
                    providerTopClearance = if (onBack != null || musicActive) 64.dp else 0.dp,
                    shouldPrepare = shouldPrepare && !NativePlaybackAccess.requiresAuthorizedStream(video.url) &&
                        !musicBlocksShorts && !VideoPresentation.active,
                    navTailClearance = navTailClearance,
                    onLike = { FeedEngagement.toggleReaction(context, "like", video.url, video.title, video.uploader, video.platform,
                        surface = "shorts", duration = video.duration.toLong(), thumbnail = video.thumbnail) },
                    onDislike = { FeedEngagement.toggleReaction(context, "dislike", video.url, video.title, video.uploader, video.platform,
                        surface = "shorts", duration = video.duration.toLong(), thumbnail = video.thumbnail) },
                    onDeleted = {
                        playbackCoordinator.resetFeed()
                        videos = videos.filterNot { it.url == video.url }
                        requestGeneration++
                        loading = false
                        retryScheduled = false
                        lastPage = -1
                        navigationCache?.clear("shorts")
                    },
                    onSave = { FeedEngagement.toggleSaved(context, video.url, video.title, video.uploader, video.platform,
                        surface = "shorts", duration = video.duration.toLong(), thumbnail = video.thumbnail) },
                    onNotInterested = { FeedEngagement.record(context, "not_interested", video.url, video.title, video.uploader, video.platform,
                        duration = video.duration.toLong(), surface = "shorts", thumbnail = video.thumbnail) },
                    onDownload = {
                        val owner = nativeAccount
                        if (MobsterCommunityMedia.isReference(video.url)) {
                            if (owner != null && owner == video.channelId && MobsterSession.accountId.value == owner)
                                scope.launch { NativeMusicDownload.enqueueWithFeedback(context,
                                    PlayerQueueItem(video.url, video.title), owner) }
                        } else if (officialYouTubeId(video.url) == null &&
                            !NativePlaybackAccess.requiresAuthorizedStream(video.url)) downloadTarget = video
                    }
                )
            }
        } else {
            Column(Modifier.align(Alignment.Center).padding(MobsterSpacing.xl),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (retryScheduled) CircularProgressIndicator(Modifier.size(28.dp), strokeWidth = 2.dp)
                Text(if (retryScheduled) "Finding content…" else "No content available",
                    style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onBackground)
                Text(if (retryScheduled) "Checking more sources." else "No eligible content right now. Try again.",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.bodyMedium,
                    textAlign = androidx.compose.ui.text.style.TextAlign.Center)
                TextButton(enabled = !retryScheduled, onClick = { scope.launch { load(0, false) } }) {
                    Icon(Icons.Outlined.Refresh, contentDescription = null)
                    Spacer(Modifier.width(8.dp))
                    Text("Retry")
                }
            }
        }

        val chromeColor = if (selectedMixed?.imagePost!=null) MaterialTheme.colorScheme.onSurface else if (videos.isNotEmpty()) Color.White else MaterialTheme.colorScheme.onBackground
        Row(
            Modifier.align(Alignment.TopCenter).fillMaxWidth().statusBarsPadding().padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.sm),
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (onBack != null) {
                IconButton(onClick = onBack) {
                    Icon(Icons.Outlined.ArrowBack, contentDescription = "Back", tint = chromeColor)
                }
            }
            if (onBack != null || videos.isEmpty()) Text(if (initialVideos.isNotEmpty()) "Shorts" else "Discover",
                color = chromeColor, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Medium)
            Spacer(Modifier.weight(1f))
            if (musicBlocksShorts && videos.isNotEmpty()) {
                TextButton(onClick = { MobsterPlaybackService.yieldMusicToShorts() }) {
                    Text("Play", color = chromeColor)
                }
            }
        }
        if (loading && videos.isNotEmpty()) {
            LinearProgressIndicator(Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(bottom = navTailClearance).height(2.dp))
        }
    }
    downloadTarget?.let { video ->
        val cookie = runCatching { CookieManager.getInstance().getCookie(video.url).orEmpty() }.getOrDefault("")
        val headers = JSONObject().apply {
            put("referer", video.url)
            put("user-agent", runCatching { WebSettings.getDefaultUserAgent(context) }.getOrDefault(""))
            if (cookie.isNotBlank()) put("cookie", cookie)
        }.toString()
        DownloadOptionsSheet(
            url = video.url,
            mediaTitle = video.title,
            onDismiss = { downloadTarget = null },
            headersJson = headers,
            thumbnailUrl = video.thumbnail
        )
    }
}

private fun shortsCreatorKey(video: ShortFeedVideo): String =
    "${video.platform}:" + video.channelId.ifBlank { video.channelUrl }.ifBlank { video.uploader }

@OptIn(UnstableApi::class)
@Composable
private fun ShortVideoPage(
    video: ShortFeedVideo, index: Int, playbackCoordinator: ShortsPlaybackCoordinator,
    isActive: Boolean, shouldPrepare: Boolean,
    providerTopClearance: androidx.compose.ui.unit.Dp,
    navTailClearance: androidx.compose.ui.unit.Dp,
    onLike: () -> Unit, onDislike: () -> Unit,
    onSave: () -> Unit, onNotInterested: () -> Unit, onDownload: () -> Unit,
    onDeleted: () -> Unit
) {
    val context = LocalContext.current
    if (ShortsEntrypointPolicy.localUri(video.url)) {
        var paused by remember(video.url) { mutableStateOf(false) }
        Box(Modifier.fillMaxSize().background(Color.Black).clickable { paused = !paused }) {
            ShortInlinePlayer(video, index, playbackCoordinator, Modifier.fillMaxSize(),
                isActive, isActive && !paused, shouldPrepare, false)
            if (paused) Icon(Icons.Outlined.PlayArrow, "Play", tint = Color.White,
                modifier = Modifier.align(Alignment.Center).size(48.dp))
            Text(video.title, color = Color.White,
                modifier = Modifier.align(Alignment.BottomStart).padding(bottom = navTailClearance + 16.dp, start = 16.dp))
        }
        return
    }
    val accountToken by YouTubeAccountSession.accessToken.collectAsState()
    val accountProfileRevision by YouTubeAccountSession.profileRevision.collectAsState()
    val actionScope = rememberCoroutineScope()
    val nativeLibraryOwner by MobsterSession.accountId.collectAsState()
    var nativeShareOpen by remember(video.url,nativeLibraryOwner) { mutableStateOf(false) }
    LaunchedEffect(isActive) { if(!isActive) nativeShareOpen=false }
    val nativeShareId=video.url.takeIf(MobsterCommunityMedia::isReference)?.substringAfterLast('/')
    val shareOwner=nativeLibraryOwner
    val deleteTarget = MobsterOwnerDeleteTarget.fromReference(shareOwner,video.channelId,video.url)
    var deleting by remember(video.url, shareOwner) { mutableStateOf(false) }
    LaunchedEffect(isActive) { if (!isActive) deleting = false }
    if (isActive && deleting && shareOwner != null && deleteTarget != null)
        MobsterOwnerDeleteDialog(shareOwner,deleteTarget,onDismiss = { deleting = false },onDeleted = onDeleted)
    if(nativeShareOpen && isActive && shareOwner!=null && nativeShareId!=null)
        MobsterNativeShareSheet(shareOwner,nativeShareId,video.title) { nativeShareOpen=false }
    val subscriptions by MobsterExternalSubscriptions.state.collectAsState()
    val creatorKey=MobsterExternalSubscriptions.key(video.platform,video.channelId,video.channelUrl)
    var creatorActionBusy by remember(creatorKey,nativeLibraryOwner) { mutableStateOf(false) }
    val creatorFollowed=subscriptions.owner==nativeLibraryOwner && subscriptions.entries.any { it.key==creatorKey }
    val nativeLibraryRevision by MobsterNativeLibrary.changes.collectAsState()
    var discussionShowing by remember(video.url, nativeLibraryOwner) { mutableStateOf(false) }
    LaunchedEffect(isActive) { if (!isActive) discussionShowing = false }
    val engagement = rememberVideoEngagementCounts(video.url, isActive, discussionShowing)
    var liked by remember(video.url, nativeLibraryOwner) {
        mutableStateOf(FeedEngagement.isLiked(context, video.url))
    }
    LaunchedEffect(accountToken, accountProfileRevision, creatorKey, video.url, nativeLibraryOwner) {
        if (nativeLibraryOwner==null && video.platform.contains("youtube",true)) {
            liked=FeedEngagement.isLiked(context,video.url) ||
                (accountToken!=null && YouTubeAccountClient.isVideoLiked(context,video.url))
        }
    }
    var disliked by remember(video.url, nativeLibraryOwner) { mutableStateOf(FeedEngagement.isDisliked(context, video.url)) }
    var saved by remember(video.url, nativeLibraryOwner) { mutableStateOf(FeedEngagement.isSaved(context, video.url)) }
    LaunchedEffect(video.url, nativeLibraryOwner, nativeLibraryRevision, isActive) {
        val id = nativeLibraryOwner ?: return@LaunchedEffect
        if (!isActive) return@LaunchedEffect
        try {
            val state = MobsterNativeLibrary.reactionState(id, video.url)
            if (MobsterSession.accountId.value == id) {
                liked = state.liked
                disliked = state.disliked
                saved = state.saved
            }
        } catch (cancelled: kotlinx.coroutines.CancellationException) { throw cancelled }
        catch (_: Exception) { /* Keep the last confirmed state. */ }
    }
    val cloudLiked by MobsterCloudInteractions.likedFlow.collectAsState()
    val cloudDisliked by MobsterCloudInteractions.dislikedFlow.collectAsState()
    val cloudSaved by MobsterCloudInteractions.savedFlow.collectAsState()
    LaunchedEffect(cloudLiked, cloudDisliked, cloudSaved, accountToken, video.url, nativeLibraryOwner) {
        if (nativeLibraryOwner != null) return@LaunchedEffect
        val cloudLikeSelected = cloudLiked.any { it.url == video.url }
        liked = if (video.platform.contains("youtube", true) && accountToken != null) {
            cloudLikeSelected || YouTubeAccountClient.isVideoLiked(context, video.url)
        } else cloudLikeSelected
        disliked = cloudDisliked.any { it.url == video.url }
        saved = cloudSaved.any { it.url == video.url }
    }
    var muted by remember(video.url) { mutableStateOf(false) }
    var hasSubtitleTracks by remember(video.url) { mutableStateOf(false) }
    var manuallyPaused by remember(video.url) { mutableStateOf(false) }
    var moreExpanded by remember(video.url) { mutableStateOf(false) }
    var qualityOpen by remember(video.url) { mutableStateOf(false) }
    var subtitleDialog by remember(video.url) { mutableStateOf<android.app.Dialog?>(null) }
    LaunchedEffect(isActive, playbackCoordinator.activeMediaId, playbackCoordinator.routeEpoch) {
        if (!isActive || playbackCoordinator.activeMediaId != video.url) {
            moreExpanded = false
            qualityOpen = false
            subtitleDialog?.dismiss()
            subtitleDialog = null
        }
    }
    DisposableEffect(video.url, playbackCoordinator) {
        onDispose { subtitleDialog?.dismiss() }
    }
    if (qualityOpen && isActive && playbackCoordinator.activeMediaId == video.url) {
        val qualityEpoch = playbackCoordinator.routeEpoch
        MobsterNativeQualitySheet(video.url, onDismiss = { qualityOpen = false },
            selectedQuality = playbackCoordinator.activeQuality) { raw ->
            if (isActive && playbackCoordinator.activeMediaId == video.url && playbackCoordinator.ownsEpoch(qualityEpoch)) {
                val switched = runCatching {
                    playbackCoordinator.switchNativeQuality(video.url,index,raw,epoch=qualityEpoch)
                }.getOrDefault(false)
                if (!switched) Toast.makeText(context, "Couldn't switch quality.", Toast.LENGTH_SHORT).show()
            }
            qualityOpen = false
        }
    }
    DisposableEffect(playbackCoordinator.player, playbackCoordinator.activeMediaId, video.url, isActive) {
        val player = playbackCoordinator.player
        val listener = object : Player.Listener {
            override fun onTracksChanged(tracks: androidx.media3.common.Tracks) {
                hasSubtitleTracks = tracks.groups.any {
                    it.type == androidx.media3.common.C.TRACK_TYPE_TEXT && it.isSupported && it.length > 0
                }
            }
        }
        val ownsPlayer = isActive && playbackCoordinator.activeMediaId == video.url
        val listenerAttached = ownsPlayer && runCatching {
            player.addListener(listener)
            true
        }.getOrDefault(false)
        hasSubtitleTracks = ownsPlayer && runCatching {
            player.currentTracks.groups.any {
                it.type == androidx.media3.common.C.TRACK_TYPE_TEXT && it.isSupported && it.length > 0
            }
        }.getOrDefault(false)
        onDispose {
            if (listenerAttached) runCatching { player.removeListener(listener) }
        }
    }
    var speedBoost by remember(video.url) { mutableStateOf(false) }
    var speedLocked by remember(video.url) { mutableStateOf(false) }
    var restoreLockedRate by remember(video.url) { mutableFloatStateOf(1f) }
    var clearScreen by remember(video.url) { mutableStateOf(false) }
    fun ownsShort(player: Player) = playbackCoordinator.player === player &&
        playbackCoordinator.activeMediaId == video.url && player.currentMediaItem?.mediaId == video.url
    fun unlockRate() {
        val player = playbackCoordinator.player
        if (speedLocked && ownsShort(player)) runCatching { player.setPlaybackSpeed(restoreLockedRate) }
        speedLocked = false
    }
    LaunchedEffect(isActive) {
        if (!isActive) { unlockRate(); clearScreen = false; moreExpanded = false }
    }
    DisposableEffect(video.url, playbackCoordinator) { onDispose { unlockRate() } }
    BackHandler(enabled = isActive && clearScreen) { clearScreen = false }
    fun syncYouTubeRating(rating: String) {
        // Mobster account reactions are private to Mobster; a provider rating
        // remains a separate legacy integration.
        if (MobsterSession.accountId.value != null) return
        if (!video.platform.contains("youtube", true)) return
        val token = accountToken
        if (token.isNullOrBlank()) {
            if (rating == "like") Toast.makeText(
                context,
                "This like is saved in Mobster. Connect YouTube in Me to like on YouTube too.",
                Toast.LENGTH_LONG
            ).show()
            return
        }
        actionScope.launch {
            runCatching { YouTubeAccountClient.rateVideo(token, video.url, rating) }
                .onSuccess {
                    YouTubeAccountClient.updateLikedVideoCache(context, video.url, rating == "like")
                }
                .onFailure {
                    Toast.makeText(context, it.localizedMessage ?: "YouTube rating action failed.", Toast.LENGTH_LONG).show()
                }
        }
    }
    val youtubeId = officialYouTubeId(video.url)
    if (youtubeId != null) {
        // Do not send a YouTube page to the Shorts extractor/preload pipeline or
        // overlay the provider's controls. Only the settled, resumed page plays.
        LaunchedEffect(isActive, youtubeId) { if (isActive) playbackCoordinator.pause() }
        var recorded by remember(video.url) { mutableStateOf(false) }
        Column(Modifier.fillMaxSize().background(Color.Black).statusBarsPadding()
            .padding(top = providerTopClearance, bottom = navTailClearance)) {
            Box(Modifier.weight(1f).fillMaxWidth()) {
                if (isActive && !discussionShowing && !moreExpanded) MobsterOfficialYouTubePlayer(youtubeId,
                    Modifier.fillMaxSize(), active = true, muted = muted, fullscreenEnabled = true,
                    onPlaybackStarted = {
                        if (!recorded) {
                            WatchHistoryStore.record(context, WatchHistoryEntry(url = video.url,
                                title = video.title, thumbnail = video.thumbnail, uploader = video.uploader,
                                platform = video.platform))
                            recorded = true
                        }
                    })
                else MobsterVideoPoster(video.url, video.thumbnail, video.title, Modifier.fillMaxSize())
            }
            Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)) {
                Text(video.title, color = Color.White, maxLines = 2, overflow = TextOverflow.Ellipsis,
                    style = MaterialTheme.typography.titleMedium)
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MobsterPlaybackCreatorAvatar(video.url, video.channelId, video.creatorAvatar, 36.dp, active = isActive)
                    Text(video.uploader + " · YouTube", Modifier.weight(1f), color = Color.White.copy(alpha = .8f),
                        style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    if (creatorKey != null) TextButton(enabled = !creatorActionBusy, onClick = {
                        val owner = nativeLibraryOwner
                        if (owner == null) Toast.makeText(context, "Sign in to follow creators.", Toast.LENGTH_SHORT).show()
                        else actionScope.launch {
                            creatorActionBusy = true
                            try { MobsterExternalSubscriptions.change(owner, creatorKey, video.uploader, !creatorFollowed) }
                            catch (cancelled: kotlinx.coroutines.CancellationException) { throw cancelled }
                            catch (_: Exception) { Toast.makeText(context, "Could not update subscription.", Toast.LENGTH_SHORT).show() }
                            finally { creatorActionBusy = false }
                        }
                    }) { Text(if (creatorFollowed) "Following" else "Follow", color = Color.White) }
                }
                Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                    verticalAlignment = Alignment.CenterVertically) {
                    ShortActionButton(if (liked) Icons.Filled.Favorite else Icons.Outlined.FavoriteBorder,
                        "Like", liked, MobsterPalette.BrandRed) {
                        if (nativeLibraryOwner == null) {
                            liked = !liked
                            if (liked) disliked = false
                            syncYouTubeRating(if (liked) "like" else "none")
                        }
                        onLike()
                    }
                    engagement?.likes?.let { count -> Text(formatShortCount(count), color = Color.White, style = MaterialTheme.typography.labelSmall) }
                    if (isActive) MobsterDiscussionAction(video.url, tint = Color.White, knownCount = engagement?.comments, onOpenChanged = { discussionShowing = it })
                    ShortActionButton(Icons.Outlined.Share, "Share") {
                        FeedEngagement.record(context, "share_intent", video.url, video.title, video.uploader, video.platform,
                            surface = "shorts", duration = video.duration.toLong(), position = index, thumbnail = video.thumbnail)
                        val send = Intent(Intent.ACTION_SEND).apply {
                            type = "text/plain"; putExtra(Intent.EXTRA_TEXT, video.url)
                        }
                        runCatching { context.startActivity(Intent.createChooser(send, "Share short")) }
                    }
                    ShortActionButton(Icons.Outlined.BookmarkBorder, "Save", saved) {
                        if (nativeLibraryOwner == null) saved = !saved
                        onSave()
                    }
                    Box {
                        ShortActionButton(Icons.Outlined.MoreVert, "More") { moreExpanded = true }
                        DropdownMenu(expanded = moreExpanded, onDismissRequest = { moreExpanded = false }) {
                            DropdownMenuItem(text = { Text(if (disliked) "Remove dislike" else "Dislike") },
                                onClick = {
                                    moreExpanded = false
                                    if (nativeLibraryOwner == null) {
                                        disliked = !disliked
                                        if (disliked) liked = false
                                        syncYouTubeRating(if (disliked) "dislike" else "none")
                                    }
                                    onDislike()
                                })
                            DropdownMenuItem(text = { Text("Not interested") }, onClick = { moreExpanded = false; onNotInterested() })
                        }
                    }
                }
            }
        }
        return
    }
    val nativeUnavailable = NativePlaybackAccess.requiresAuthorizedStream(video.url)
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        Box(
            Modifier.fillMaxSize().pointerInput(video.url, isActive) {
                awaitEachGesture {
                    val down = awaitFirstDown(requireUnconsumed = true)
                    val player = playbackCoordinator.player
                    if (!isActive || !ownsShort(player)) return@awaitEachGesture
                    val edge = minOf(48.dp.toPx(), size.width * .2f)
                    val edgePress = down.position.x <= edge || down.position.x >= size.width - edge
                    val tapped = withTimeoutOrNull<Boolean>(viewConfiguration.longPressTimeoutMillis) {
                        while (true) {
                            val event = awaitPointerEvent(PointerEventPass.Main)
                            val change = event.changes.firstOrNull { it.id == down.id } ?: return@withTimeoutOrNull false
                            if (change.isConsumed || event.changes.count { it.pressed } > 1 ||
                                (change.position - down.position).getDistance() >= viewConfiguration.touchSlop) return@withTimeoutOrNull false
                            if (!change.pressed) { change.consume(); return@withTimeoutOrNull true }
                        }
                        @Suppress("UNREACHABLE_CODE")
                        false
                    }
                    if (tapped == true) {
                        if (ownsShort(player)) { if (clearScreen) clearScreen = false else manuallyPaused = !manuallyPaused }
                        return@awaitEachGesture
                    }
                    if (tapped != null || !edgePress || !ownsShort(player) || !player.isPlaying || speedLocked) return@awaitEachGesture
                    val previousRate = player.playbackParameters.speed
                    var lockedByGesture = false
                    try {
                        player.setPlaybackSpeed(2f)
                        speedBoost = true
                        while (true) {
                            val event = awaitPointerEvent(PointerEventPass.Initial)
                            val change = event.changes.firstOrNull { it.id == down.id } ?: break
                            if (!change.pressed || change.isConsumed || !ownsShort(player) || event.changes.count { it.pressed } > 1) break
                            change.consume()
                            if (change.position.y - down.position.y >= 64.dp.toPx()) {
                                lockedByGesture = true
                                restoreLockedRate = previousRate
                                speedLocked = true
                                speedBoost = false
                            }
                        }
                    } finally {
                        if (!lockedByGesture && ownsShort(player)) runCatching { player.setPlaybackSpeed(previousRate) }
                        speedBoost = false
                    }
                }
            }
        ) {
            ShortInlinePlayer(
                video = video,
                index = index,
                coordinator = playbackCoordinator,
                modifier = Modifier.fillMaxSize(),
                isActive = isActive,
                shouldPlay = isActive && !manuallyPaused,
                shouldPrepare = shouldPrepare,
                muted = muted
            )
        }
        if (speedBoost || speedLocked) Text(
            if (speedLocked) "2× locked · Tap to reset" else "2× speed",
            color = Color.White,
            modifier = Modifier.align(Alignment.TopCenter).statusBarsPadding().padding(top = 56.dp)
                .clickable(enabled = speedLocked) { unlockRate() }
                .background(Color.Black.copy(alpha = .65f), RoundedCornerShape(20.dp))
                .padding(horizontal = 14.dp, vertical = 8.dp)
        )
        AnimatedVisibility(
            visible = !clearScreen && manuallyPaused && isActive && playbackCoordinator.activeMediaId == video.url,
            enter = fadeIn(),
            exit = fadeOut(),
            modifier = Modifier.align(Alignment.Center)
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                MobsterPlayerCenterButton(isPlaying = !manuallyPaused, onClick = { manuallyPaused = !manuallyPaused },
                    buttonSize = 56.dp, iconSize = 30.dp, backgroundAlpha = .38f)
                IconButton(onClick = { muted = !muted },
                    modifier = Modifier.size(48.dp).background(Color.Black.copy(alpha = .38f), CircleShape)) {
                    Icon(if (muted) Icons.Outlined.VolumeOff else Icons.Outlined.VolumeUp,
                        if (muted) "Unmute" else "Mute", tint = Color.White)
                }
            }
        }
        if (!clearScreen) {
        Box(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(192.dp + navTailClearance)
            .background(androidx.compose.ui.graphics.Brush.verticalGradient(
                listOf(Color.Transparent, Color.Black.copy(alpha = 0.72f)))))
        val pausedHere = manuallyPaused && isActive && playbackCoordinator.activeMediaId == video.url
        if (pausedHere) {
            val player = playbackCoordinator.player
            val duration = player.duration
            if (duration > 0 && player.isCurrentMediaItemSeekable) {
                var position by remember(video.url, player) { mutableLongStateOf(player.currentPosition.coerceAtLeast(0L)) }
                MobsterSlimSeekBar(position, duration, onSeek = {
                    if (player.currentMediaItem?.mediaId == video.url) {
                        position = it
                        player.seekTo(it)
                    }
                }, modifier = Modifier.align(Alignment.BottomCenter).fillMaxWidth()
                    .padding(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 8.dp + navTailClearance))
            }
        }
        Column(Modifier.align(Alignment.BottomStart).fillMaxWidth()
            .padding(start = MobsterSpacing.md, end = 68.dp, bottom = navTailClearance + (if (pausedHere) 84.dp else MobsterSpacing.xxl)),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                MobsterPlaybackCreatorAvatar(video.url, video.channelId, video.creatorAvatar, 36.dp, active = isActive)
                Column(Modifier.weight(1f)) {
                    Text(video.uploader.ifBlank { "Creator unavailable" }, color = Color.White,
                        modifier = Modifier.clickable(enabled = video.channelUrl.startsWith("https://") ||
                            video.channelUrl.startsWith("http://")) {
                            runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, android.net.Uri.parse(video.channelUrl))) }
                        },
                        style = MaterialTheme.typography.bodySmall, maxLines = 1,
                        overflow = TextOverflow.Ellipsis)
                }
                if (creatorKey!=null) Surface(onClick = {
                    val owner=nativeLibraryOwner
                    if(owner==null) Toast.makeText(context,"Sign in to Mobster to follow creators.",Toast.LENGTH_SHORT).show()
                    else if(!creatorActionBusy) actionScope.launch {
                        creatorActionBusy=true
                        try { MobsterExternalSubscriptions.change(owner,creatorKey,video.uploader,!creatorFollowed) }
                        catch(cancelled:kotlinx.coroutines.CancellationException) { throw cancelled }
                        catch(_:Exception) { Toast.makeText(context,"Could not update subscription.",Toast.LENGTH_SHORT).show() }
                        finally { creatorActionBusy=false }
                    }
                }, enabled = !creatorActionBusy,
                    shape = RoundedCornerShape(50),
                    color = if (creatorFollowed) Color.White.copy(alpha = .2f) else Color.White) {
                    Text(if (creatorActionBusy) "…" else if (creatorFollowed) "Following" else if (video.platform.contains("youtube", true)) "Subscribe" else "Follow",
                        Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
                        color = if (creatorFollowed) Color.White else Color.Black,
                        style = MaterialTheme.typography.labelMedium)
                }
            }
            Text(video.title.removeSuffix(" - YouTube"), color = Color.White, style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.Medium, maxLines = 2, overflow = TextOverflow.Ellipsis)
            // Keep required license attribution, but never expose the provider/source
            // name in the user-facing Shorts overlay.
            if (video.license.isNotBlank()) {
                Text(
                    video.license,
                    modifier = Modifier.clickable(enabled = video.licenseUrl.startsWith("https://")) {
                        runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, android.net.Uri.parse(video.licenseUrl))) }
                    },
                    color = Color.White.copy(alpha = 0.88f),
                    style = MaterialTheme.typography.labelSmall,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }
        }
        Column(
            Modifier.align(Alignment.BottomEnd).padding(end = 8.dp, bottom = 92.dp + navTailClearance),
            verticalArrangement = Arrangement.spacedBy(4.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            ShortActionButton(
                if (liked) Icons.Filled.Favorite else Icons.Outlined.FavoriteBorder,
                "Like", liked, MobsterPalette.BrandRed
            ) {
                if (nativeLibraryOwner != null) onLike()
                else {
                    liked = !liked
                    if (liked) disliked = false
                    onLike()
                    syncYouTubeRating(if (liked) "like" else "none")
                }
            }
            engagement?.likes?.let { count ->
                Text(formatShortCount(count), color = Color.White,
                    style = MaterialTheme.typography.labelSmall)
            }
            if (isActive) MobsterDiscussionAction(video.url, tint = Color.White,
                knownCount = engagement?.comments, onOpenChanged = { discussionShowing = it })
            ShortActionButton(Icons.Outlined.Share, "Share") share@{
                if(nativeLibraryOwner!=null && nativeShareId!=null) {
                    nativeShareOpen=true
                    return@share
                }
                FeedEngagement.record(
                    context, "share_intent", video.url, video.title,
                    video.uploader, video.platform, surface = "shorts",
                    duration = video.duration.toLong(), position = index,
                    thumbnail = video.thumbnail
                )
                val send = Intent(Intent.ACTION_SEND).apply {
                    type = "text/plain"
                    putExtra(Intent.EXTRA_TEXT, video.url)
                }
                runCatching {
                    context.startActivity(Intent.createChooser(send, "Share short"))
                }.onFailure {
                    Toast.makeText(context, "Unable to share this video.", Toast.LENGTH_SHORT).show()
                }
            }

        }
        Box(Modifier.align(Alignment.TopEnd).statusBarsPadding().padding(end = 8.dp)) {
                ShortActionButton(Icons.Outlined.MoreVert, "More actions") {
                    moreExpanded = true
                }
                DropdownMenu(
                    expanded = moreExpanded,
                    onDismissRequest = { moreExpanded = false }
                ) {
                    if (!nativeUnavailable) DropdownMenuItem(text = { Text("Clear screen") }, onClick = { moreExpanded = false; clearScreen = true })
                    if (!nativeUnavailable) DropdownMenuItem(
                        text = { Text(if (muted) "Unmute" else "Mute") },
                        leadingIcon = { Icon(if (muted) Icons.Outlined.VolumeOff else Icons.Outlined.VolumeUp, null) },
                        onClick = { moreExpanded = false; muted = !muted }
                    )
                    if (isActive && playbackCoordinator.activeMediaId == video.url &&
                        MobsterCommunityMedia.isReference(video.url)) {
                        DropdownMenuItem(
                            text = { Text("Video quality") },
                            onClick = { moreExpanded = false; qualityOpen = true }
                        )
                    }
                    if (!nativeUnavailable && hasSubtitleTracks) DropdownMenuItem(
                        text = { Text("Subtitles") },
                        leadingIcon = { Icon(Icons.Outlined.ClosedCaption, null) },
                        onClick = {
                            moreExpanded = false
                            val player = playbackCoordinator.player
                            val epoch = playbackCoordinator.routeEpoch
                            if (isActive && ownsShort(player) && playbackCoordinator.ownsEpoch(epoch)) {
                                subtitleDialog?.dismiss()
                                subtitleDialog = showShortsSubtitleSelectionDialog(context, player) {
                                    playbackCoordinator.ownsEpoch(epoch) && ownsShort(player)
                                }
                            }
                        }
                    )
                    DropdownMenuItem(
                        text = { Text(if (disliked) "Remove dislike" else "Dislike") },
                        leadingIcon = { Icon(Icons.Outlined.ThumbDown, null) },
                        onClick = {
                            moreExpanded = false
                            if (nativeLibraryOwner != null) onDislike()
                            else {
                                disliked = !disliked
                                if (disliked) liked = false
                                onDislike()
                                syncYouTubeRating(if (disliked) "dislike" else "none")
                            }
                        }
                    )
                    DropdownMenuItem(
                        text = { Text(if (saved) "Remove from saved" else "Save") },
                        leadingIcon = { Icon(Icons.Outlined.BookmarkBorder, null) },
                        onClick = {
                            moreExpanded = false
                            if (nativeLibraryOwner == null) saved = !saved
                            onSave()
                        }
                    )
                    DropdownMenuItem(
                        text = { Text("Not interested") },
                        leadingIcon = { Icon(Icons.Outlined.Block, null) },
                        onClick = { moreExpanded = false; onNotInterested() }
                    )
                    if (deleteTarget != null) DropdownMenuItem(
                        text = { Text("Delete", color = MaterialTheme.colorScheme.error) },
                        onClick = { moreExpanded = false; deleting = true }
                    )
                    if (!nativeUnavailable && (!MobsterCommunityMedia.isReference(video.url) ||
                            (nativeLibraryOwner != null && nativeLibraryOwner == video.channelId))) DropdownMenuItem(
                        text = { Text("Download") },
                        leadingIcon = { Icon(Icons.Outlined.Download, null) },
                        onClick = { moreExpanded = false; onDownload() }
                    )
                }
            }
        }

    }
}

@OptIn(UnstableApi::class)
private fun showShortsSubtitleSelectionDialog(context: Context, player: Player,
                                               canControl: () -> Boolean): android.app.Dialog? {
    val available = runCatching {
        player.currentTracks.groups.any { group ->
            group.type == androidx.media3.common.C.TRACK_TYPE_TEXT &&
                group.isSupported && group.length > 0
        }
    }.getOrElse {
        android.util.Log.w("MobsterShorts", "Could not inspect subtitle tracks on the active player type=${it.javaClass.simpleName}")
        false
    }
    if (!available) {
        Toast.makeText(context, "No subtitles available for this video.", Toast.LENGTH_SHORT).show()
        return null
    }
    return runCatching {
        val guarded = object : androidx.media3.common.ForwardingPlayer(player) {
            override fun setTrackSelectionParameters(parameters: androidx.media3.common.TrackSelectionParameters) {
                if (canControl()) super.setTrackSelectionParameters(parameters)
            }
        }
        androidx.media3.ui.TrackSelectionDialogBuilder(
            context, "Subtitles", guarded, androidx.media3.common.C.TRACK_TYPE_TEXT
        ).setShowDisableOption(true).build().also { it.show() }
    }.getOrElse {
        android.util.Log.e("MobsterShorts", "Could not open subtitle selector type=${it.javaClass.simpleName}")
        Toast.makeText(context, "Subtitle controls are temporarily unavailable.", Toast.LENGTH_SHORT).show()
        null
    }
}

@Composable
private fun ShortActionButton(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    description: String,
    selected: Boolean = false,
    selectedColor: Color = MobsterPalette.BrandRed,
    onClick: () -> Unit
) {
    val tint by animateColorAsState(
        targetValue = if (selected) selectedColor else Color.White,
        label = "short-action-tint"
    )
    val scale by animateFloatAsState(
        targetValue = if (selected) 1.08f else 1f,
        label = "short-action-scale"
    )
    IconButton(onClick = onClick, modifier = Modifier.size(48.dp)) {
        Icon(
            imageVector = icon,
            contentDescription = description,
            tint = tint,
            modifier = Modifier.size(22.dp).graphicsLayer {
                scaleX = scale
                scaleY = scale
            }
        )
    }
}

private fun isTransientDiscoveryFailure(error: Throwable): Boolean {
    var current: Throwable? = error
    repeat(10) {
        val cause = current ?: return false
        if (cause.javaClass.simpleName in setOf(
                "UnknownHostException", "SocketTimeoutException", "ConnectException",
                "NoRouteToHostException", "EOFException", "InterruptedIOException"
            )
        ) return true
        val message = cause.message.orEmpty().lowercase()
        if (listOf(
                "timed out", "timeout", "connection reset", "connection refused",
                "temporary failure", "network is unreachable", "502", "503", "504", "429"
            ).any { message.contains(it) }
        ) return true
        current = cause.cause
    }
    return false
}

private fun isTransientResolverFailure(message: String): Boolean {
    val value = message.lowercase()
    return listOf(
        "timed out", "timeout", "connection reset", "connection refused",
        "temporary failure", "network is unreachable", "http error 500",
        "http error 502", "http error 503", "http error 504", "429"
    ).any { value.contains(it) }
}

private fun shouldRefreshShortStream(error: androidx.media3.common.PlaybackException): Boolean {
    val codeName = error.errorCodeName.uppercase()
    if (codeName.contains("DRM")) return false
    if (listOf("IO", "SOURCE", "PARSING", "DECODER").any { codeName.contains(it) }) return true
    var cause: Throwable? = error
    repeat(12) {
        val current = cause ?: return false
        if (current is HttpDataSource.InvalidResponseCodeException) {
            return current.responseCode in setOf(401, 403, 404, 410, 416, 429, 500, 502, 503, 504)
        }
        val name = current.javaClass.simpleName
        if (name in setOf(
                "UnknownHostException", "SocketTimeoutException", "ConnectException",
                "NoRouteToHostException", "EOFException", "ParserException",
                "UnrecognizedInputFormatException", "InvalidResponseCodeException"
            )
        ) return true
        cause = current.cause
    }
    return false
}

@Composable
private fun ShortInlinePlayer(
    video: ShortFeedVideo,
    index: Int,
    coordinator: ShortsPlaybackCoordinator,
    modifier: Modifier,
    isActive: Boolean,
    shouldPlay: Boolean,
    shouldPrepare: Boolean,
    muted: Boolean
) {
    val context = LocalContext.current
    val pageUrl = video.url
    val local = ShortsEntrypointPolicy.localUri(pageUrl)
    val thumbnail = video.thumbnail
    if (NativePlaybackAccess.requiresAuthorizedStream(pageUrl)) {
        LaunchedEffect(isActive, coordinator, coordinator.routeEpoch, pageUrl) {
            if (isActive) coordinator.pause()
        }
        NativePlaybackUnavailable(pageUrl, thumbnail, video.title, modifier, showReason = isActive)
        return
    }
    var prepared by remember(pageUrl) { mutableStateOf(false) }
    var failure by remember(pageUrl) { mutableStateOf("") }
    var buffering by remember(pageUrl) { mutableStateOf(true) }
    var firstFrameRendered by remember(pageUrl) { mutableStateOf(false) }
    var historyRecorded by remember(pageUrl) { mutableStateOf(false) }
    var prepareStartedAt by remember(pageUrl) { mutableStateOf(0L) }
    var resolverRefreshToken by remember(pageUrl) { mutableIntStateOf(0) }
    var manualRetryGeneration by remember(pageUrl) { mutableIntStateOf(0) }
    val nativeRecovery = remember(pageUrl) { NativeGrantRecovery() }
    var recoveringNative by remember(pageUrl) { mutableStateOf(false) }
    val recoveryScope = rememberCoroutineScope()
    val activeNow by rememberUpdatedState(isActive)
    val routeEpoch = coordinator.routeEpoch
    val currentNativeSession by MobsterSession.sessionGeneration.collectAsState()
    LaunchedEffect(currentNativeSession) {
        if (MediaPlaybackCache.isAccountScoped(pageUrl) && prepared && !coordinator.hasSource(pageUrl)) {
            prepared = false
            firstFrameRendered = false
            nativeRecovery.reset()
        }
    }

    val resolverHeadersJson = remember(pageUrl) {
        JSONObject().apply {
            put("referer", pageUrl)
            put("user-agent", runCatching { WebSettings.getDefaultUserAgent(context) }.getOrDefault(""))
        }.toString()
    }

    LaunchedEffect(pageUrl, index, shouldPrepare, prepared, resolverRefreshToken, manualRetryGeneration, routeEpoch,
        if (MediaPlaybackCache.isAccountScoped(pageUrl)) currentNativeSession else null) {
        if (!shouldPrepare || failure.isNotBlank() || !coordinator.ownsEpoch(routeEpoch)) return@LaunchedEffect
        if (prepared) {
            // A warm source can be evicted while its composable survives.
            if (!coordinator.hasSource(pageUrl)) prepared = false
            return@LaunchedEffect
        }
        try {
            if (local) {
                val item = MediaItem.Builder().setMediaId(pageUrl).setUri(pageUrl).build()
                val source = androidx.media3.exoplayer.source.DefaultMediaSourceFactory(context).createMediaSource(item)
                if (coordinator.register(item, source, index, null, null, routeEpoch)) {
                    prepared = true
                    buffering = true
                }
                return@LaunchedEffect
            }
            val resolverStartedAtMs = SystemClock.elapsedRealtime()
            android.util.Log.i(
                "MobsterPlaybackMetrics",
                "stage=resolve_start surface=shorts attempt=$resolverRefreshToken host=" +
                    runCatching { android.net.Uri.parse(pageUrl).host.orEmpty() }.getOrDefault("unknown")
            )
            val fallbackHeight = when (resolverRefreshToken) {
                0 -> null
                1 -> 720
                else -> 480
            }
            val raw = PlaybackStreamResolver.resolve(
                context,
                pageUrl,
                resolverHeadersJson,
                forceRefresh = resolverRefreshToken > 0 || manualRetryGeneration > 0,
                preferredVideoCodec = if (resolverRefreshToken > 0) "avc1" else null,
                maxVideoHeight = fallbackHeight
            )
            val result = JSONObject(raw)
            val nativeGeneration = result.optLong("native_session_generation", -1L).takeIf { it >= 0L }
            val nativeHlsDeadlineMs = result.optLong("native_hls_deadline_ms", 0L).takeIf { it > 0L }
            if (result.optBoolean("ok") && MediaPlaybackCache.isAccountScoped(pageUrl) &&
                nativeGeneration != MobsterSession.sessionGeneration.value) return@LaunchedEffect
            android.util.Log.i(
                "MobsterPlaybackMetrics",
                "stage=resolve_complete surface=shorts attempt=$resolverRefreshToken " +
                    "duration_ms=${SystemClock.elapsedRealtime() - resolverStartedAtMs} " +
                    "success=${result.optBoolean("ok")} provider=${result.optString("provider_id", "unknown")}"
            )
            if (!result.optBoolean("ok")) {
                val detail = result.optString("error", "This source did not provide a playable video stream.")
                val errorCode = result.optString("error_code")
                val restricted = errorCode in setOf(
                    "authentication_required", "access_denied", "provider_verification_required", "drm_protected"
                )
                val transientFailure = result.optBoolean("retryable") || isTransientResolverFailure(detail)
                val canTryLowerQuality = errorCode in setOf(
                    "compatible_stream_unavailable", "compatible_codec_unavailable"
                )
                if (resolverRefreshToken < 2 && (transientFailure || canTryLowerQuality) && !restricted) {
                    if (transientFailure) delay(400L * (resolverRefreshToken + 1))
                    android.util.Log.w(
                        "MobsterPlaybackMetrics",
                        "surface=shorts resolver_fallback_retry attempt=${resolverRefreshToken + 1} code=$errorCode"
                    )
                    resolverRefreshToken += 1
                    failure = ""
                } else {
                    failure = when {
                        restricted -> "This video requires access through the original platform."
                        errorCode == "rate_limited" ->
                            "The provider is temporarily limiting requests. Try again later."
                        errorCode in setOf("tls_certificate_invalid", "tls_handshake_failed") -> detail
                        else -> "This video couldn't be played right now. Retry or open the original source."
                    }
                }
                return@LaunchedEffect
            }

            val stream = result.optString("url")
            val videoTrack = result.optString("video_url")
            val audioTrack = result.optString("audio_url")
            val streamHeaders = readSafePlaybackHeaders(result.optJSONObject("http_headers"))
            val videoHeaders = readSafePlaybackHeaders(result.optJSONObject("video_headers"))
            val audioHeaders = readSafePlaybackHeaders(result.optJSONObject("audio_headers"))
            val subtitleConfigurations = buildList {
                MobsterNativeCaption.configuration(result, pageUrl)?.let { add(it) }
                val subtitleArray = result.optJSONArray("subtitles")
                if (subtitleArray != null) for (subtitleIndex in 0 until subtitleArray.length()) {
                    val track = subtitleArray.optJSONObject(subtitleIndex) ?: continue
                    val trackUrl = track.optString("url")
                    val language = track.optString("language")
                    val mime = when (track.optString("ext").lowercase()) {
                        "vtt" -> MimeTypes.TEXT_VTT
                        "srt" -> MimeTypes.APPLICATION_SUBRIP
                        "ttml" -> MimeTypes.APPLICATION_TTML
                        "ass", "ssa" -> MimeTypes.TEXT_SSA
                        else -> null
                    }
                    if ((trackUrl.startsWith("https://") || trackUrl.startsWith("http://")) && mime != null) {
                        val configuration = MediaItem.SubtitleConfiguration.Builder(android.net.Uri.parse(trackUrl))
                            .setMimeType(mime)
                            .setLanguage(language)
                            .setLabel(track.optString("name").ifBlank { language })
                            .setRoleFlags(androidx.media3.common.C.ROLE_FLAG_SUBTITLE)
                        if (track.optBoolean("is_default", false)) {
                            configuration.setSelectionFlags(androidx.media3.common.C.SELECTION_FLAG_DEFAULT)
                        }
                        add(configuration.build())
                    }
                }
            }

            val mediaItem: MediaItem
            val mediaSource: androidx.media3.exoplayer.source.MediaSource
            var standbyFactory: (() -> androidx.media3.exoplayer.source.MediaSource)? = null
            val mediaSourceBuildStartedAtMs = SystemClock.elapsedRealtime()
            if (videoTrack.isNotBlank() && audioTrack.isNotBlank()) {
                mediaItem = MediaItem.Builder().setMediaId(pageUrl).setUri(videoTrack)
                    .setMimeType(MobsterInstantPlaybackEngine.inferMimeType(videoTrack, result.optString("mime_type")))
                    .setSubtitleConfigurations(subtitleConfigurations).build()
                val videoSource = MediaPlaybackCache.mediaSourceFactory(context, videoHeaders, playbackIdentity = pageUrl, sessionGeneration = nativeGeneration, nativeHlsDeadlineMs = nativeHlsDeadlineMs)
                    .createMediaSource(mediaItem)
                val audioSource = MediaPlaybackCache.mediaSourceFactory(context, audioHeaders, playbackIdentity = pageUrl, sessionGeneration = nativeGeneration, nativeHlsDeadlineMs = nativeHlsDeadlineMs)
                    .createMediaSource(MediaItem.fromUri(audioTrack))
                mediaSource = MergingMediaSource(true, videoSource, audioSource)
                android.util.Log.d(
                    "MobsterPlaybackMetrics",
                    "stage=media_source_built surface=shorts mode=merged_tracks " +
                        "media_source_build_ms=${SystemClock.elapsedRealtime() - mediaSourceBuildStartedAtMs}"
                )
            } else if (stream.startsWith("https://") || stream.startsWith("http://")) {
                val progressiveMp4 = ShortsPoolPolicy.progressiveMp4(stream, result.optString("mime_type"))
                mediaItem = MediaItem.Builder().setMediaId(pageUrl).setUri(stream)
                    .setMimeType(if (progressiveMp4) MimeTypes.VIDEO_MP4 else
                        MobsterInstantPlaybackEngine.inferMimeType(stream, result.optString("mime_type")))
                    .setSubtitleConfigurations(subtitleConfigurations).build()
                mediaSource = MediaPlaybackCache.mediaSourceFactory(context, streamHeaders, playbackIdentity = pageUrl, sessionGeneration = nativeGeneration, nativeHlsDeadlineMs = nativeHlsDeadlineMs)
                    .createMediaSource(mediaItem)
                // Only explicitly finite, progressive MP4 sources get a second
                // independent MediaSource. Merged/live streams
                // keep the existing single-player preload path.
                if (video.duration in 1..180 && !result.optBoolean("is_live") &&
                    progressiveMp4 && !MobsterCommunityMedia.isReference(pageUrl)) {
                    standbyFactory = { MediaPlaybackCache.mediaSourceFactory(context, streamHeaders, playbackIdentity = pageUrl, sessionGeneration = nativeGeneration, nativeHlsDeadlineMs = nativeHlsDeadlineMs).createMediaSource(mediaItem) }
                }
                android.util.Log.d(
                    "MobsterPlaybackMetrics",
                    "stage=media_source_built surface=shorts mode=single " +
                        "media_source_build_ms=${SystemClock.elapsedRealtime() - mediaSourceBuildStartedAtMs}"
                )
            } else {
                if (resolverRefreshToken < 2) {
                    resolverRefreshToken += 1
                    failure = ""
                } else {
                    failure = if (local) "Could not play this local video. Retry." else "This video couldn't be played right now. Retry or open the original source."
                }
                return@LaunchedEffect
            }

            android.util.Log.d(
                "MobsterPlaybackMetrics",
                "stage=source_registered surface=shorts resolve_to_register_ms=" +
                    (SystemClock.elapsedRealtime() - resolverStartedAtMs)
            )
            kotlinx.coroutines.currentCoroutineContext().ensureActive()
            if (!coordinator.register(mediaItem, mediaSource, index, standbyFactory, nativeGeneration, routeEpoch))
                return@LaunchedEffect
            prepared = true
            buffering = true
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            android.util.Log.e("MobsterShorts", "Short playback preparation failed host=${runCatching { Uri.parse(pageUrl).host }.getOrNull() ?: "unknown"} error=${error.javaClass.simpleName}")
            val detail = error.message ?: "Playback unavailable"
            if (resolverRefreshToken < 2 && isTransientResolverFailure(detail)) {
                delay(400L * (resolverRefreshToken + 1))
                resolverRefreshToken += 1
                failure = ""
            } else {
                failure = if (local) "Could not play this local video. Retry." else "This video couldn't be played right now. Retry or open the original source."
            }
        }
    }

    LaunchedEffect(prepared, isActive, shouldPlay, muted, pageUrl, index, failure, routeEpoch) {
        if (!coordinator.ownsEpoch(routeEpoch)) return@LaunchedEffect
        if (isActive && (!prepared || failure.isNotBlank())) {
            coordinator.awaitingSource(index)
        }
        if (prepared && failure.isBlank()) {
            if (shouldPlay) {
                if (!coordinator.hasSource(pageUrl)) {
                    prepared = false
                    firstFrameRendered = false
                    buffering = true
                    return@LaunchedEffect
                }
                val sourceChanged = coordinator.activate(pageUrl, index, true, muted, routeEpoch)
                if (sourceChanged) {
                    firstFrameRendered = false
                    buffering = true
                    prepareStartedAt = SystemClock.elapsedRealtime()
                }
            } else {
                coordinator.deactivate(pageUrl, retainStandby = !isActive)
            }
        }
    }

    // The active media identity and captured account must both match.
    val evidenceOwner=MobsterFeedOwner.capture()
    val evidence=remember(pageUrl,evidenceOwner) { WatchEvidenceMeter() }
    fun reportWatch(player:Player,force:Boolean=false) {
        if(local || !evidenceOwner.matchesCurrent() || !coordinator.ownsEpoch(routeEpoch) ||
            coordinator.activeMediaId != pageUrl) return
        evidence.takeReport(force)?.let { seconds ->
            FeedEngagement.record(context,"watch_duration",pageUrl,video.title,video.uploader,video.platform,
                value=seconds,duration=(player.duration/1000L).takeIf { it>0 } ?: video.duration.toLong(),
                surface="shorts",thumbnail=thumbnail)
        }
    }
    LaunchedEffect(shouldPlay,pageUrl,evidenceOwner,routeEpoch) {
        evidence.discontinuity()
        if(!shouldPlay || local) return@LaunchedEffect
        try {
            while(coordinator.ownsEpoch(routeEpoch)) {
                val player=coordinator.player
                val playing=player.isPlaying && player.currentMediaItem?.mediaId==pageUrl && evidenceOwner.matchesCurrent()
                val now = SystemClock.elapsedRealtime()
                evidence.sample(now,player.currentPosition,playing,player.playbackParameters.speed)
                if (MobsterCommunityMedia.isReference(pageUrl))
                    nativeRecovery.sample(now, player.currentPosition, playing)
                if(playing) {
                    if(!historyRecorded) {
                        historyRecorded=true
                        WatchHistoryStore.record(context,WatchHistoryEntry(pageUrl,video.title,thumbnail,video.uploader,video.platform))
                        FeedEngagement.record(context,"watch_start",pageUrl,video.title,video.uploader,video.platform,
                            duration=video.duration.toLong(),surface="shorts",thumbnail=thumbnail)
                    }
                    reportWatch(player)
                }
                delay(500)
            }
        } finally {
            val player=coordinator.player
            if(coordinator.ownsEpoch(routeEpoch) && player.currentMediaItem?.mediaId==pageUrl)
                reportWatch(player,true)
            nativeRecovery.interrupt()
            evidence.discontinuity()
        }
    }

    val activeNativePlayer = coordinator.player
    val ownsNativePlayer = coordinator.activeMediaId == pageUrl
    DisposableEffect(activeNativePlayer, pageUrl, evidenceOwner, isActive, ownsNativePlayer, routeEpoch) {
        if (!isActive || !ownsNativePlayer || !coordinator.ownsEpoch(routeEpoch)) {
            onDispose { }
        } else {
            val player = activeNativePlayer
            var bufferingStartedAt = 0L
            var bufferingEvents = 0
            var totalBufferingMs = 0L
            val listener = object : Player.Listener {
                override fun onPositionDiscontinuity(oldPosition:Player.PositionInfo,newPosition:Player.PositionInfo,reason:Int) {
                    nativeRecovery.interrupt()
                    evidence.discontinuity()
                }
                override fun onIsPlayingChanged(isPlaying:Boolean) {
                    if(coordinator.ownsEpoch(routeEpoch) && player.currentMediaItem?.mediaId==pageUrl && !isPlaying) {
                        reportWatch(player,true)
                        evidence.discontinuity()
                    }
                }
                override fun onPlaybackStateChanged(playbackState: Int) {
                    if (!coordinator.ownsEpoch(routeEpoch) || player.currentMediaItem?.mediaId != pageUrl) return
                    buffering = playbackState == Player.STATE_BUFFERING
                    if (playbackState == Player.STATE_BUFFERING && bufferingStartedAt == 0L) {
                        bufferingStartedAt = SystemClock.elapsedRealtime()
                    } else if (playbackState == Player.STATE_READY && bufferingStartedAt > 0L) {
                        val elapsed = SystemClock.elapsedRealtime() - bufferingStartedAt
                        totalBufferingMs += elapsed
                        bufferingEvents += 1
                        if (firstFrameRendered) MobsterFeedMetrics.record(MobsterFeedMetrics.Surface.SHORTS, MobsterFeedMetrics.Metric.REBUFFER_MS, elapsed)
                        android.util.Log.d("MobsterPlaybackMetrics",
                            "surface=shorts rebuffer_ms=$elapsed events=$bufferingEvents total_ms=$totalBufferingMs")
                        bufferingStartedAt = 0L
                    }
                    if(playbackState==Player.STATE_ENDED) {
                        reportWatch(player,true)
                        if(!local && evidenceOwner.matchesCurrent() && evidence.takeCompletion(player.duration))
                            FeedEngagement.record(context,"watch_complete",pageUrl,video.title,video.uploader,video.platform,
                                duration=(player.duration/1000L).coerceAtLeast(0),surface="shorts",thumbnail=thumbnail)
                    }
                }

                override fun onRenderedFirstFrame() {
                    if (!coordinator.ownsEpoch(routeEpoch) || player.currentMediaItem?.mediaId != pageUrl) return
                    firstFrameRendered = true
                    buffering = false
                    if (prepareStartedAt > 0L) {
                        MobsterFeedMetrics.elapsed(MobsterFeedMetrics.Surface.SHORTS, MobsterFeedMetrics.Metric.VIDEO_FIRST_FRAME_MS, prepareStartedAt)
                        android.util.Log.i("MobsterPlaybackMetrics",
                            "stage=first_frame surface=shorts activation_to_frame_ms=${SystemClock.elapsedRealtime() - prepareStartedAt}")
                        prepareStartedAt = 0L
                    }
                }

                override fun onPlayerError(error: androidx.media3.common.PlaybackException) {
                    if (!coordinator.ownsEpoch(routeEpoch) || player.currentMediaItem?.mediaId != pageUrl) return
                    MobsterFeedMetrics.record(MobsterFeedMetrics.Surface.SHORTS, MobsterFeedMetrics.Metric.PLAYBACK_ERROR, 1)
                    android.util.Log.e("MobsterShorts", "Shorts playback failed host=${runCatching { Uri.parse(pageUrl).host }.getOrNull() ?: "unknown"} error=${error.javaClass.simpleName}")
                    buffering = false
                    if (MobsterCommunityMedia.isReference(pageUrl)) {
                        if (recoveringNative) return
                        val owner = MobsterSession.accountId.value
                        if (owner == null || nativeRecovery.attempts >= 2) {
                            failure = "This video couldn't be played after recovery attempts."
                            return
                        }
                        recoveringNative = true
                        buffering = true
                        val failedItem = player.currentMediaItem
                        val retryGeneration = manualRetryGeneration
                        val sessionGeneration = MobsterSession.sessionGeneration.value
                        fun stillFailedSource() = activeNow && coordinator.ownsEpoch(routeEpoch) && coordinator.activeMediaId == pageUrl &&
                            coordinator.player === player && player.currentMediaItem == failedItem &&
                            player.playerError === error && manualRetryGeneration == retryGeneration &&
                            MobsterSession.sessionGeneration.value == sessionGeneration &&
                            MobsterSession.accountId.value == owner && evidenceOwner.matchesCurrent()
                        recoveryScope.launch {
                            try {
                                // Allow the error dispatch to finish before inspecting ownership.
                                kotlinx.coroutines.yield()
                                var switched = false
                                while (!switched && stillFailedSource()) {
                                    val tier = nativeRecovery.nextQuality(coordinator.activeQuality) ?: break
                                    val raw = MobsterCommunityMedia.resolvePlayback(pageUrl,tier)
                                    kotlinx.coroutines.currentCoroutineContext().ensureActive()
                                    if (!stillFailedSource()) return@launch
                                    switched = coordinator.switchNativeQuality(pageUrl,index,raw,recovery=true,epoch=routeEpoch)
                                }
                                if (!switched && stillFailedSource()) {
                                    failure = "This video couldn't be played after recovery attempts."
                                }
                            } catch (cancelled: kotlinx.coroutines.CancellationException) { throw cancelled }
                            catch (_: Exception) {
                                if (stillFailedSource())
                                    failure = "This video couldn't be played after recovery attempts."
                            } finally { recoveringNative = false }
                        }
                        return
                    }
                    if (resolverRefreshToken < 2 && shouldRefreshShortStream(error)) {
                        android.util.Log.w(
                            "MobsterPlaybackMetrics",
                            "surface=shorts stream_refresh_retry attempt=${resolverRefreshToken + 1}"
                        )
                        resolverRefreshToken += 1
                        prepared = false
                        failure = ""
                    } else {
                        failure = "This video couldn't be played after recovery attempts. Open the original source or try another video."
                    }
                }
            }
            player.addListener(listener)
            // A promoted standby may already be READY before the UI attaches.
            if (player.currentMediaItem?.mediaId == pageUrl && player.playbackState == Player.STATE_READY)
                listener.onPlaybackStateChanged(Player.STATE_READY)
            onDispose { runCatching { player.removeListener(listener) } }
        }
    }

    Box(modifier) {
        if (!isActive) {
            if (!local) MobsterVideoPoster(pageUrl, thumbnail, contentDescription = null,
                modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
        } else if (failure.isNotBlank()) {
            Box(Modifier.fillMaxSize().background(Color.Black), contentAlignment = Alignment.Center) {
                Column(
                    Modifier.fillMaxWidth().padding(MobsterSpacing.xl),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)
                ) {
                    Text(failure, color = Color.White)
                    Row(horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                        TextButton(onClick = {
                            failure = ""
                            prepared = false
                            firstFrameRendered = false
                            buffering = true
                            resolverRefreshToken = 0
                            nativeRecovery.reset()
                            manualRetryGeneration += 1
                        }) { Text("Retry") }
                        if (!local) TextButton(onClick = {
                            runCatching {
                                context.startActivity(Intent(Intent.ACTION_VIEW, android.net.Uri.parse(pageUrl)))
                            }
                        }) { Text("Open original") }
                    }
                }
            }
        } else if (!prepared || !ownsNativePlayer) {
            if (!local) MobsterVideoPoster(pageUrl, thumbnail, contentDescription = null,
                modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
            ShortsVideoLoader()
        } else {
            AndroidView(
                modifier = Modifier.fillMaxSize(),
                factory = { ctx ->
                    SwipeThroughPlayerView(ctx).apply {
                        useController = false
                        resizeMode = androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_FIT
                        setShutterBackgroundColor(android.graphics.Color.TRANSPARENT)
                    }
                },
                update = { view ->
                    val owned = coordinator.ownsEpoch(routeEpoch) && coordinator.activeMediaId == pageUrl
                    MobsterVideoSurface.attach(view, activeNativePlayer.takeIf { owned }, MobsterVideoSurface.Role.INLINE)
                },
                onRelease = MobsterVideoSurface::detach
            )
            if (!firstFrameRendered) {
                if (!local) MobsterVideoPoster(pageUrl, thumbnail, contentDescription = null,
                    modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
            }
            if (!firstFrameRendered || buffering) {
                ShortsVideoLoader()
            }
        }
    }
}


private class SwipeThroughPlayerView(context: Context) : PlayerView(context) {
    init {
        // This is a video surface, not a touch controller. Let Compose's
        // VerticalPager own vertical gestures instead of allowing PlayerView
        // to claim the gesture stream after a few page transitions.
        useController = false
        isClickable = false
        isFocusable = false
        isFocusableInTouchMode = false
        configureMobsterSubtitleStyle(12f, 0.045f)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean = false
}

@Composable
private fun ShortsVideoLoader() {
    // One viewport-sized loading layer belongs to the active player. Do not
    // compose a second poster/player-shaped card over the same video surface.
    Box(
        Modifier.fillMaxSize().background(Color.Black.copy(alpha = .52f)),
        contentAlignment = Alignment.Center
    ) {
        CircularProgressIndicator(
            modifier = Modifier.size(32.dp),
            color = Color.White,
            strokeWidth = 2.5.dp
        )
    }
}
