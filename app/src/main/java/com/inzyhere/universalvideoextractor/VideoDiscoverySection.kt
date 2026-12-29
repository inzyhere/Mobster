package com.inzyhere.universalvideoextractor

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.res.Configuration
import android.content.Intent
import android.net.Uri
import java.net.HttpURLConnection
import java.net.URL
import android.webkit.CookieManager
import org.json.JSONArray
import android.widget.Toast
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.background
import androidx.compose.foundation.Image
import androidx.compose.ui.res.painterResource
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.FavoriteBorder
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material.icons.outlined.ThumbDown
import androidx.compose.material.icons.outlined.ThumbUp
import androidx.compose.material.icons.filled.ThumbUp
import androidx.compose.material.icons.filled.Bookmark
import androidx.compose.material.icons.outlined.BookmarkBorder
import androidx.compose.material.icons.outlined.OpenInNew
import androidx.compose.material.icons.outlined.MoreHoriz
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Email
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.Groups
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.TextButton
import androidx.compose.material.ExperimentalMaterialApi
import androidx.compose.material.pullrefresh.pullRefresh
import androidx.compose.material.pullrefresh.rememberPullRefreshState
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.key
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.mutableLongStateOf
import java.time.Instant
import android.os.SystemClock
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage
import com.google.firebase.auth.FirebaseAuth
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.async
import kotlinx.coroutines.delay
import kotlinx.coroutines.FlowPreview
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.debounce
import androidx.compose.runtime.snapshotFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.math.abs
import org.json.JSONObject

private data class FeedVideo(
    val id: String,
    val title: String,
    val url: String,
    val thumbnail: String,
    val uploader: String,
    val duration: Int,
    val platform: String,
    val viewCount: Long = 0L,
    val likeCount: Long = 0L,
    val creatorFollowers: Long = 0L,
    val channelId: String = "",
    val channelUrl: String = "",
    val creatorAvatar: String = "",
    val sourceUrl: String = "",
    val license: String = "",
    val licenseUrl: String = "",
    val isLive: Boolean = false,
    val liveStatus: String = "",
    val width: Int = 0,
    val height: Int = 0,
    val nativeShort: Boolean = false,
    val language:String = ""
) {
    val isShort: Boolean
        get() {
            if (nativeShort) return true
            val normalizedUrl = url.lowercase()
            val host = runCatching { Uri.parse(url).host.orEmpty().lowercase() }.getOrDefault("")
            if (normalizedUrl.contains("/shorts/") || normalizedUrl.contains("/reel/") ||
                (host.endsWith("tiktok.com") && normalizedUrl.contains("/video/")) ||
                (host.endsWith("twitch.tv") && (normalizedUrl.contains("/clip/") || host.startsWith("clips."))) ||
                (host.endsWith("kick.com") && (normalizedUrl.contains("/clip/") || normalizedUrl.contains("/clips/")))) return true
            if (duration !in 1..180 || width !in 1..16384 || height !in 1..16384) return false
            val ratio = width.toFloat() / height.toFloat()
            return ratio.isFinite() && ratio in 0.45f..0.85f
        }

    /** Home uses a landscape frame for long-form videos; only explicit Shorts/Reels
     * routes retain a vertical frame. The dedicated Shorts surface is always vertical. */
    val isMusic: Boolean
        get() = platform.equals("SoundCloud", ignoreCase = true) ||
            platform.equals("Bandcamp", ignoreCase = true)

    val aspectRatio: Float
        get() {
            val normalizedUrl = url.lowercase()
            val host = runCatching { Uri.parse(url).host.orEmpty().lowercase() }.getOrDefault("")
            val isExplicitShort = nativeShort || normalizedUrl.contains("/shorts/") ||
                normalizedUrl.contains("/reel/") ||
                (host.endsWith("tiktok.com") && normalizedUrl.contains("/video/")) ||
                (host.endsWith("twitch.tv") && (normalizedUrl.contains("/clip/") || host.startsWith("clips."))) ||
                (host.endsWith("kick.com") && (normalizedUrl.contains("/clip/") || normalizedUrl.contains("/clips/")))
            val measuredRatio = if (width in 1..16384 && height in 1..16384) {
                width.toFloat() / height.toFloat()
            } else 0f
            // Some extractors normalize Shorts/Reels to a /watch URL. Use
            // dimensions as a second signal, but never turn an ordinary
            // long-form upload into a vertical card just because it is portrait.
            val isMeasuredShort = duration in 1..180 &&
                measuredRatio.isFinite() && measuredRatio in 0.45f..0.85f
            if (!isExplicitShort && !isMeasuredShort) return 16f / 9f
            return if (measuredRatio.isFinite() && measuredRatio in 0.45f..0.85f) {
                measuredRatio
            } else 9f / 16f
        }
}

private fun parseDiscoveryVideos(json: JSONObject): List<FeedVideo> {
    val array = json.optJSONArray("videos")
    return buildList {
        if (array != null) for (i in 0 until array.length()) {
            val item = array.optJSONObject(i) ?: continue
            val url = item.optString("url")
            if (!url.startsWith("https://") && !url.startsWith("http://")) continue
            add(FeedVideo(
                item.optString("id", url),
                item.optString("title", "Video"),
                url,
                item.optString("thumbnail"),
                item.optString("uploader"),
                item.optInt("duration"),
                item.optString("platform", "Video"),
                item.optLong("view_count"),
                item.optLong("like_count"),
                item.optLong("channel_follower_count"),
                item.optString("channel_id"), item.optString("channel_url"),
                item.optString("creator_avatar"), item.optString("source_url"),
                item.optString("license"), item.optString("license_url"),
                item.optBoolean("is_live"), item.optString("live_status"), item.optInt("width"), item.optInt("height"),
                language=item.optString("language")
            ))
        }
    }
}

private data class HomeNavigationSnapshot(
    val rows: List<FeedVideo>, val query: String, val page: Int,
    val hasMore: Boolean, val anchor: String?, val offset: Int,
    val continuation:String="{}"
)

/** Same-account, short-lived native feed reuse; never serialized to disk. */
private data class NativeHomeNavigationSnapshot(
    val rows: List<NativePost>, val page: NativePage, val publicationRevision: Long, val contentRevision: Long, val sessionGeneration:Long
)

private data class FeedPlaylist(
    val id: String,
    val title: String,
    val url: String,
    val thumbnail: String,
    val uploader: String,
    val videoCount: Int,
    val platform: String
)

private fun isGenericHomeDiscoveryQuery(value: String): Boolean {
    val query = value.trim().lowercase()
    return query.isBlank() || query in setOf("popular videos", "trending videos", "for you") ||
        query.startsWith("trending videos in ") ||
        query.startsWith("popular entertainment videos in ")
}

private fun isTransientHomeDiscoveryFailure(error: Throwable): Boolean {
    var current: Throwable? = error
    repeat(12) {
        val cause = current ?: return false
        if (cause is java.net.UnknownHostException ||
            cause is java.net.SocketTimeoutException ||
            cause is java.net.ConnectException ||
            cause is java.net.NoRouteToHostException ||
            cause is java.io.EOFException ||
            cause is java.io.InterruptedIOException
        ) return true
        val message = cause.message.orEmpty().lowercase()
        if (listOf("timed out", "timeout", "connection reset", "connection refused",
                "temporary failure", "network is unreachable", "http 429", "http 502",
                "http 503", "http 504").any { message.contains(it) }) return true
        current = cause.cause
    }
    return false
}

@OptIn(ExperimentalMaterialApi::class, FlowPreview::class)
@Composable
fun VideoDiscoverySection(
    modifier: Modifier = Modifier,
    homeReselectKey: Int = 0,
    initialFeedQuery: String = "",
    onSearch: () -> Unit = {},
    onOpenNotifications: () -> Unit = {},
    onOpenMovies: () -> Unit = {},
    onOpenMusic: (() -> Unit)? = null,
    onOpenCommunity: (() -> Unit)? = null,
    onBackFromCommunity: (() -> Unit)? = null,
    musicTailClearance: androidx.compose.ui.unit.Dp = 0.dp
) {
    val context = LocalContext.current
    val lifecycleOwner = androidx.lifecycle.compose.LocalLifecycleOwner.current
    var homeScreenResumed by remember(lifecycleOwner) {
        mutableStateOf(lifecycleOwner.lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED))
    }
    androidx.compose.runtime.DisposableEffect(lifecycleOwner) {
        val observer = androidx.lifecycle.LifecycleEventObserver { _, event ->
            when (event) {
                androidx.lifecycle.Lifecycle.Event.ON_RESUME -> homeScreenResumed = true
                androidx.lifecycle.Lifecycle.Event.ON_PAUSE,
                androidx.lifecycle.Lifecycle.Event.ON_STOP -> homeScreenResumed = false
                else -> Unit
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose {
            lifecycleOwner.lifecycle.removeObserver(observer)
            // The ownership-scoped disposal below stops only Home's inline player.
        }
    }
    val isLandscape = LocalConfiguration.current.orientation == Configuration.ORIENTATION_LANDSCAPE
    val accountToken by YouTubeAccountSession.accessToken.collectAsState()
    val playbackTuning by MobsterInstantPlaybackEngine.observeTuning(context).collectAsState()
    val scope = rememberCoroutineScope()
    // Search input stays empty; discovery runs independently.
    val navigationCache = LocalMobsterFeedNavigation.current
    val liveSurface = initialFeedQuery.equals("Live videos", true)
    val navigationKey = if (liveSurface) "live" else "home"
    val memorySnapshot = remember(navigationCache, initialFeedQuery) {
        if (liveSurface) null else navigationCache?.read(navigationKey, HomeNavigationSnapshot::class.java,
            if (navigationKey == "live") 60_000L else 300_000L)
    }
    val diskSnapshot = remember(navigationCache, initialFeedQuery) {
        if (!liveSurface && memorySnapshot == null) navigationCache?.disk?.read(navigationKey) else null
    }
    val navigationSnapshot = memorySnapshot ?: diskSnapshot?.let { saved ->
        HomeNavigationSnapshot(saved.rows.map { row ->
            FeedVideo(row.key, row.title, row.key, row.artwork, row.creator, row.duration, row.platform,
                width = row.width, height = row.height)
        }, initialFeedQuery, saved.page, true, saved.anchor, saved.offset)
    }
    var query by remember { mutableStateOf(navigationSnapshot?.query ?: initialFeedQuery) }
    var feedQuery by remember { mutableStateOf(navigationSnapshot?.query ?: initialFeedQuery) }
    var videos by remember { mutableStateOf(navigationSnapshot?.rows.orEmpty().distinctBy { MobsterFeedIdentity.key(it.url) }) }
    var snapshotStale by remember { mutableStateOf(diskSnapshot?.isStale == true) }
    var playlists by remember { mutableStateOf(emptyList<FeedPlaylist>()) }
    var loading by remember { mutableStateOf(navigationSnapshot == null || diskSnapshot?.isStale == true) }
    // A newer refresh/search invalidates older in-flight results so slow providers
    // cannot overwrite the feed the user most recently requested.
    var showOpenDiscovery by remember(initialFeedQuery) { mutableStateOf(false) }
    var showNativeRooms by remember(initialFeedQuery) { mutableStateOf(false) }
    var communityRoom by remember(initialFeedQuery) { mutableStateOf<MobsterNativeLiveApi.Room?>(null) }
    var communitySelection by remember(initialFeedQuery) { mutableStateOf<Pair<String,List<CommunityLiveEntry>>?>(null) }
    var requestGeneration by remember { mutableIntStateOf(0) }
    var providerContinuation by remember { mutableStateOf(memorySnapshot?.continuation ?: "{}") }
    var page by remember { mutableIntStateOf(navigationSnapshot?.page ?: 0) }
    var hasMore by remember { mutableStateOf(navigationSnapshot?.hasMore ?: true) }
    var consecutiveEmptyPages by remember { mutableIntStateOf(0) }
    val restoredIndex = navigationSnapshot?.let {
        MobsterFeedRestore.index(it.rows, it.anchor) { row -> row.url }
    } ?: 0
    val listState = rememberLazyListState(restoredIndex, navigationSnapshot?.offset ?: 0)
    var discoveryHeaderVisible by remember { mutableStateOf(true) }
    LaunchedEffect(listState) {
        var previousIndex = 0
        var previousOffset = 0
        snapshotFlow {
            listState.firstVisibleItemIndex to listState.firstVisibleItemScrollOffset
        }.distinctUntilChanged().collect { (index, offset) ->
            val movingDown = index > previousIndex ||
                (index == previousIndex && offset > previousOffset + 2)
            val movingUp = index < previousIndex ||
                (index == previousIndex && offset < previousOffset - 2)
            when {
                index == 0 && offset == 0 -> discoveryHeaderVisible = true
                movingDown -> discoveryHeaderVisible = false
                movingUp -> discoveryHeaderVisible = true
            }
            previousIndex = index
            previousOffset = offset
        }
    }
    var message by remember { mutableStateOf(if (navigationSnapshot == null) "Loading your feed…" else "Restored your feed") }
    val interestOwner by MobsterSession.accountId.collectAsState()
    val retired=remember(interestOwner,navigationCache,requestGeneration,feedQuery) { RetiredFeedIdentities() }
    val unreadCount = mobsterUnreadCount(interestOwner, homeScreenResumed && !showNativeRooms && !showOpenDiscovery)
    var communityRooms by remember(interestOwner, requestGeneration) { mutableStateOf(emptyList<MobsterNativeLiveApi.Room>()) }
    var communityNext by remember(interestOwner, requestGeneration) { mutableStateOf<MobsterNativeLiveApi.Continuation?>(null) }
    var communityLoaded by remember(interestOwner, requestGeneration) { mutableStateOf(false) }
    var communityLoading by remember(interestOwner, requestGeneration) { mutableStateOf(false) }
    var communityError by remember(interestOwner, requestGeneration) { mutableStateOf(false) }
    var communityNoGrowth by remember(interestOwner, requestGeneration) { mutableIntStateOf(0) }
    var communityRetry by remember(interestOwner, requestGeneration) { mutableIntStateOf(0) }
    var communityClock by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
    var communityWall by remember { mutableStateOf(Instant.now()) }

    val homeLiveEnabled = !liveSurface && interestOwner != null && MobsterLivePlayback.configured &&
        isGenericHomeDiscoveryQuery(feedQuery)
    val roomDiscoveryEnabled = liveSurface || homeLiveEnabled
    val communityBrowseVisible = roomDiscoveryEnabled && homeScreenResumed &&
        !showNativeRooms && !showOpenDiscovery && communitySelection == null

    suspend fun loadCommunityRooms(cursor: MobsterNativeLiveApi.Continuation?) {
        if (!communityBrowseVisible || communityLoading) return
        val expectedOwner = interestOwner
        val expectedGeneration = requestGeneration
        communityLoading = true
        communityError = false
        try {
            val result = MobsterNativeLiveApi.page(expectedOwner,cursor)
            kotlinx.coroutines.currentCoroutineContext().ensureActive()
            if (MobsterSession.accountId.value != expectedOwner || requestGeneration != expectedGeneration) return
            val eligible = result.rooms.filter { room ->
                room.state=="live" && Instant.now().isBefore(room.end) && (liveSurface || room.viewerAccess) &&
                    !isCreatorSuppressed(FeedEngagement.hiddenCreators(context),"Mobster",room.creator,room.creatorId)
            }
            val previous = communityRooms.size
            val fresh = eligible.associateBy { it.roomId }
            communityRooms = ((if (cursor==null) emptyList() else communityRooms.map { fresh[it.roomId] ?: it }) +
                eligible).distinctBy { it.roomId }
            communityNext = result.next
            communityLoaded = true
            communityNoGrowth = MobsterFeedIdentity.noGrowth(previous,communityRooms.size,communityNoGrowth)
        } catch (cancelled: kotlinx.coroutines.CancellationException) { throw cancelled }
        catch (_: Exception) {
            if (MobsterSession.accountId.value==expectedOwner && requestGeneration==expectedGeneration)
                communityError=true
        } finally { communityLoading=false }
    }

    LaunchedEffect(communityBrowseVisible,interestOwner,requestGeneration,communityRetry) {
        if (communityBrowseVisible &&
            (!communityLoaded || communityError)) {
            loadCommunityRooms(if (communityLoaded) communityNext else null)
        }
    }
    LaunchedEffect(communityBrowseVisible) {
        if (communityBrowseVisible) while (true) {
            communityClock=SystemClock.elapsedRealtime()
            communityWall=Instant.now()
            delay(5000)
        }
    }
    MobsterAutomaticTail(listState,listOf("community",interestOwner,requestGeneration,communityRetry,communityBrowseVisible),4,
        candidate={
            if (communityBrowseVisible &&
                communityLoaded && !communityLoading && !communityError && communityNoGrowth<3) communityNext else null
        }) { cursor -> loadCommunityRooms(cursor) }

    LaunchedEffect(interestOwner, homeScreenResumed) {
        if (homeScreenResumed) interestOwner?.let { MobsterCreatorSuppression.refresh(context, it) }
    }
    var nativeRefresh by remember(interestOwner) { mutableIntStateOf(0) }
    val publicationRevision by MobsterHomePublication.revision.collectAsState()
    val remoteContentRevision=MobsterRealtimeRevision(interestOwner,"content","relationships")
    val nativeEnabled = interestOwner != null && !liveSurface && isGenericHomeDiscoveryQuery(feedQuery)
    val nativeSessionGeneration by MobsterSession.sessionGeneration.collectAsState()
    val nativeDisk = remember(interestOwner,nativeSessionGeneration,nativeEnabled) {
        interestOwner?.takeIf { nativeEnabled }?.let { MobsterNativeFeedRepository(context,it,nativeSessionGeneration,"home") }
    }
    var nativeDiskHydrated by remember(nativeDisk) { mutableStateOf(false) }
    val warmNative = remember(navigationCache, interestOwner, feedQuery, nativeSessionGeneration) {
        if (!nativeEnabled) null else navigationCache?.read("native-home",
            NativeHomeNavigationSnapshot::class.java, 60_000L)?.takeIf {
                it.publicationRevision == publicationRevision && it.contentRevision == remoteContentRevision && it.sessionGeneration==nativeSessionGeneration
            }
    }
    var nativeMedia by remember(interestOwner, feedQuery, navigationCache, nativeSessionGeneration) {
        mutableStateOf(warmNative?.rows.orEmpty())
    }
    MobsterRealtimeRefresh(interestOwner,remoteContentRevision,!homeScreenResumed || liveSurface || communitySelection!=null,
        initialApplied = remoteContentRevision) { nativeRefresh++ }
    var nativePageState by remember(interestOwner, feedQuery, publicationRevision, nativeRefresh,nativeSessionGeneration) {
        mutableStateOf(warmNative?.takeIf {
            nativeRefresh == 0 && it.publicationRevision == publicationRevision &&
                it.contentRevision == remoteContentRevision
        }?.page)
    }
    var nativeLoading by remember(interestOwner, feedQuery, publicationRevision, nativeRefresh,nativeSessionGeneration) { mutableStateOf(false) }
    suspend fun loadNative(previous: NativePage?) {
        val owner = interestOwner ?: return
        if (nativeLoading) return
        nativeLoading = true
        val expected = MobsterFeedOwner.capture()
        val expectedGeneration = requestGeneration
        val expectedRefresh = nativeRefresh
        val expectedPublication = publicationRevision
        val expectedContent = remoteContentRevision
        val expectedSession = nativeSessionGeneration
        val guard = { expected.matchesCurrent() && MobsterSession.accountId.value == owner &&
            MobsterSession.sessionGeneration.value==expectedSession &&
            expectedGeneration == requestGeneration && expectedRefresh == nativeRefresh &&
            expectedPublication == publicationRevision && expectedContent == remoteContentRevision }
        try {
            if (previous==null && !nativeDiskHydrated && nativeRefresh==0) {
                nativeDiskHydrated=true
                if(nativeMedia.isEmpty()) {
                    val restored=try { nativeDisk?.read().orEmpty() }
                    catch(cancelled:kotlinx.coroutines.CancellationException) { throw cancelled }
                    catch(_:Exception) { emptyList() }
                    if(guard() && nativeMedia.isEmpty()) {
                        val blocked=MobsterNativeFeedDiskCache.blocked(owner)
                        nativeMedia=restored.filterNot {
                        it.reference in blocked || "native:"+it.id in retired || isCreatorSuppressed(FeedEngagement.hiddenCreators(context),"Mobster",it.creator,it.creatorId)
                    } }
                }
            }
            var appendNative=previous!=null
            val fresh=try { nativePage(owner,"home",previous) }
            catch(failure:AccountError) {
                if(previous==null || failure.code!="invalid_feed_session" || !guard()) throw failure
                appendNative=false
                nativePage(owner,"home")
            }
            if (guard()) {
                nativePageState = fresh
                nativeMedia = MobsterFeedIdentity.merge(if (!appendNative) emptyList() else nativeMedia,
                    fresh.posts.filterNot { "native:"+it.id in retired || it.row.optBoolean("notInterested") ||
                        isCreatorSuppressed(FeedEngagement.hiddenCreators(context), "Mobster", it.creator, it.creatorId) }) { it.id }
                // Cache only bounded public native metadata in this account's
                // navigation holder; grants/continuations never reach disk.
                if (nativeMedia.size <= MobsterFeedRestore.MAX_ROWS)
                    navigationCache?.write("native-home", NativeHomeNavigationSnapshot(
                        nativeMedia.toList(), fresh, expectedPublication, expectedContent,expectedSession))
                else navigationCache?.clearMemory("native-home")
                try {
                    val visible=listState.layoutInfo.visibleItemsInfo.mapNotNull { it.key as? String }.toSet()
                    val anchor=nativeMedia.firstOrNull { it.reference in visible || "native:"+it.id in visible }?.id
                    nativeDisk?.save(fresh.posts.filterNot { "native:"+it.id in retired ||
                        isCreatorSuppressed(FeedEngagement.hiddenCreators(context),"Mobster",it.creator,it.creatorId) },
                        appendNative,anchor,guard)
                } catch(cancelled:kotlinx.coroutines.CancellationException) { throw cancelled }
                catch(_:Exception) { /* Keep the live response even when local storage fails. */ }
            }
        } catch (cancelled: kotlinx.coroutines.CancellationException) { throw cancelled }
        catch (failure: AccountError) {
            if(guard() && failure.status in setOf(401,403,404)) {
                nativeMedia=emptyList(); nativePageState=null
                navigationCache?.clearMemory("native-home")
                try { nativeDisk?.clear() } catch(c:kotlinx.coroutines.CancellationException) { throw c } catch(_:Exception) {}
            }
        }
        catch (_: Exception) { /* Visible cached rows and other sources remain usable. */ }
        finally { nativeLoading = false }
    }
    LaunchedEffect(nativeEnabled, interestOwner, feedQuery, homeScreenResumed, nativeRefresh, publicationRevision,nativeSessionGeneration) {
        if (!nativeEnabled) nativeMedia = emptyList()
        else if (homeScreenResumed && nativePageState == null) loadNative(null)
    }
    MobsterAutomaticTail(listState, listOf(interestOwner, feedQuery, publicationRevision, nativeRefresh), 4,
        candidate = { if (homeScreenResumed && nativeEnabled) nativePageState?.cursor.takeUnless { nativeLoading } else null }) {
        nativePageState?.let { loadNative(it) }
    }
    // All eligible formats enter one ranking pool. Only the already exposed
    // prefix is protected from reordering; new candidates compete with unseen rows.
    var rankedKeys by remember(interestOwner,feedQuery,requestGeneration) {
        mutableStateOf<List<String>>(emptyList())
    }
    var rankReady by remember(interestOwner,feedQuery,requestGeneration) { mutableStateOf(false) }
    val rowsByKey = remember(videos,nativeMedia,nativeEnabled,liveSurface) {
        val provider = (if(liveSurface) videos.filter { it.isLive && it.liveStatus !in
            setOf("is_upcoming","was_live","post_live","not_live") } else videos)
            .map { it to null }
        val native = if(nativeEnabled) nativeMedia.map { null to it } else emptyList()
        (provider + native).associateBy { it.first?.url ?: it.second!!.reference }
    }
    val displayRoomRows = if(roomDiscoveryEnabled) communityRooms.filter { communityWall.isBefore(it.end) }
        .associateBy(::communityRoomKey) else emptyMap()
    val subscriptionState by MobsterExternalSubscriptions.state.collectAsState()
    val adaptiveRevision=rememberAdaptiveRankingRevision(homeScreenResumed && !liveSurface &&
        isGenericHomeDiscoveryQuery(feedQuery),interestOwner)
    val exposedRankKeys=remember(interestOwner,feedQuery,requestGeneration) { linkedSetOf<String>() }
    val rankDisplayMap=rowsByKey.map { (id,row) ->
        (row.first?.url ?: row.second?.takeIf { it.kind=="video" && !it.carousel }?.reference ?: "native:"+row.second!!.id) to id
    }.toMap()
    val currentRankDisplayMap by rememberUpdatedState(rankDisplayMap)
    fun visibleRankKeys():Set<String> = listState.layoutInfo.visibleItemsInfo.mapNotNull { info ->
        (info.key as? String)?.let { currentRankDisplayMap[it] ?: it }
    }.toSet()
    LaunchedEffect(listState,interestOwner,feedQuery,requestGeneration) {
        snapshotFlow { visibleRankKeys() }.collect { exposedRankKeys.addAll(it) }
    }
    LaunchedEffect(rowsByKey,displayRoomRows,subscriptionState,remoteContentRevision,adaptiveRevision,interestOwner,feedQuery,requestGeneration) {
        if(liveSurface) return@LaunchedEffect
        val owner=MobsterFeedOwner.capture()
        val generation=requestGeneration
        val rankedQuery=feedQuery
        val candidates = rowsByKey.values.map { (video,post) ->
            if(video!=null) FeedCandidate(video.url,video.title,video.uploader,video.platform,
                video.channelId,video.duration,video.viewCount,video.likeCount,
                mediaType=if(video.isLive) "live" else "video",channelUrl=video.channelUrl,language=video.language.ifBlank { post?.row?.optString("language").orEmpty() })
            else FeedCandidate(post!!.reference,post.title,post.creator,"Mobster",post.creatorId,
                post.duration,post.row.optLong("viewCount"),post.row.optLong("likeCount"),
                mediaType=post.kind,following=post.row.optBoolean("following"),language=post.row.optString("language"))
        } + displayRoomRows.map { (id,room) ->
            FeedCandidate(id,room.title,room.creator,"Mobster",room.creatorId,0,0,0,mediaType="live")
        }
        val byKey=candidates.associateBy { it.url }
        // Protect the high-water mark, not just the current viewport. Scrolling
        // backwards must not reshuffle content the user has already seen.
        val prior=if(rankReady) rankedKeys else rowsByKey.keys.toList()
        val (prefix,tail)=planMixedHomeRanking(prior,exposedRankKeys+visibleRankKeys(),byKey.keys.toList())
        val window=tail
        val ordered=rankMixedPage(context,window.mapNotNull(byKey::get),"home",maxRanked=120)
        if(!owner.matchesCurrent() || requestGeneration!=generation || feedQuery!=rankedQuery) return@LaunchedEffect
        // Recheck the viewport after Python returns. Preserve all newly exposed
        // rows and leave more distant candidates in their existing order.
        val available=(prior+byKey.keys).distinct().filter { it in byKey }
        val latestPrefix=protectedFeedPrefix(available,exposedRankKeys+visibleRankKeys())
        rankedKeys=applyAdaptiveFeedOrder(available,(prefix+latestPrefix).distinct(),window,ordered)
        rankReady=true
    }
    val mixedRows = remember(rowsByKey,rankedKeys,rankReady,liveSurface) {
        val ordered = if (liveSurface || !rankReady) rowsByKey.values else rankedKeys.mapNotNull(rowsByKey::get)
        ordered.map { (video,post) ->
            (video ?: post?.takeIf { it.kind=="video" && !it.carousel }?.asFeedVideo()) to post
        }
    }
    val playbackRows = remember(mixedRows) { mixedRows.mapNotNull { it.first } }
    val displayVideoRows = remember(mixedRows) {
        mixedRows.associateBy { it.first?.url ?: "native:" + it.second!!.id }
    }
    val rankToDisplay=rowsByKey.mapValues { (_,row) ->
        row.first?.url ?: row.second?.takeIf { it.kind=="video" && !it.carousel }?.reference ?: "native:"+row.second!!.id
    }
    var previousCommunityOrder by remember(interestOwner,requestGeneration) { mutableStateOf(emptyList<String>()) }
    val displayKeys = if(liveSurface) mergeCommunityLiveOrder(previousCommunityOrder,
        displayRoomRows.keys.toList(),displayVideoRows.keys.toList())
        else if(!rankReady) displayVideoRows.keys.toList()
        else rankedKeys.mapNotNull { id -> if(id in displayRoomRows) id else rankToDisplay[id]?.takeIf { it in displayVideoRows } }
    if(liveSurface && previousCommunityOrder!=displayKeys) SideEffect { previousCommunityOrder=displayKeys }
    // Checkpoint the displayed order, never transient rooms or private grants.
    fun homeSnapshot(limit:Int):FeedSnapshotSelection<FeedVideo> {
        val visible=listState.layoutInfo.visibleItemsInfo.mapNotNull { it.key as? String }
        val index=visible.firstNotNullOfOrNull { key -> displayKeys.indexOf(key).takeIf { it>=0 } } ?: 0
        return selectFeedSnapshot(displayKeys,index,limit) { key ->
            val row=displayVideoRows[key]?.first
            row?.takeIf { !it.isLive && it.liveStatus !in setOf("is_live","is_upcoming","post_live") &&
                MobsterFeedRestore.publicPage(it.url) }?.let { safe -> safe.copy(
                thumbnail=MobsterFeedRestore.publicArtwork(safe.thumbnail),
                creatorAvatar="",sourceUrl="",channelUrl="",licenseUrl="") }
        }
    }
    fun homeOffset(anchor:String?):Int =
        if(anchor!=null && anchor==listState.layoutInfo.visibleItemsInfo.firstOrNull()?.key)
            listState.firstVisibleItemScrollOffset else 0
    val saveHomeMemory by rememberUpdatedState<()->Unit>({
        if(!liveSurface && !loading && !snapshotStale && feedQuery==initialFeedQuery) {
            val saved=homeSnapshot(MobsterFeedRestore.MAX_ROWS)
            val anchor=saved.anchor?.url
            if(saved.rows.isNotEmpty()) navigationCache?.write(navigationKey,
                HomeNavigationSnapshot(saved.rows,feedQuery,page,hasMore,anchor,homeOffset(anchor),
                    MobsterWarmFeedContinuation.bounded(providerContinuation)))
        }
    })
    androidx.compose.runtime.DisposableEffect(navigationCache,navigationKey) {
        onDispose { saveHomeMemory() }
    }
    MobsterFeedCheckpoint(navigationKey,!liveSurface && navigationCache!=null) {
        if(!loading && feedQuery==initialFeedQuery) {
            val saved=homeSnapshot(navigationCache?.disk?.maxRows ?: MobsterFeedDiskStore.MAX_ROWS)
            val anchor=saved.anchor?.url
            if(saved.rows.isNotEmpty()) navigationCache?.disk?.write(navigationKey,MobsterFeedDiskStore.Snapshot(
                saved.rows.map { row -> MobsterFeedDiskStore.Row(row.url,row.title,row.uploader,row.platform,
                    row.thumbnail,row.duration,row.width,row.height) },anchor,homeOffset(anchor),page,snapshotStale))
        }
    }
    fun openCommunityViewer(selected: String) {
        val rows=displayKeys.mapNotNull { rowKey ->
            val room=displayRoomRows[rowKey]
            if (room!=null) {
                if (interestOwner!=null && MobsterLivePlayback.configured && room.viewerAccess &&
                    room.status(communityClock,communityWall)=="Live at last check") CommunityLiveEntry.Native(room)
                else null
            } else {
                val video=displayVideoRows[rowKey]?.first ?: return@mapNotNull null
                if (!video.isLive || video.liveStatus in setOf("is_upcoming","was_live","post_live","not_live")) return@mapNotNull null
                val provider=video.platform.trim().lowercase()
                val providerId=mobsterPulseProviderStreamId(provider,video.id,video.url)
                val pulseId=providerId?.let { mobsterPulseStreamId(provider,it) }
                CommunityLiveEntry.External(PlayerQueueItem(url=video.url,title=video.title,
                    thumbnail=video.thumbnail,uploader=video.uploader,platform=video.platform,
                    channelId=video.channelId,channelUrl=video.channelUrl),provider,providerId,pulseId)
            }
        }
        val window=communityViewerWindow(rows,selected)
        if (window.isNotEmpty()) communitySelection=selected to window
    }
    var learnedCategories by remember(navigationCache, interestOwner) { mutableStateOf(homeFeedCategories()) }
    val selectedCategory = feedQuery.takeIf { it.isNotBlank() && initialFeedQuery.isBlank() }
    val feedCategories = (listOf("For you") + listOfNotNull(selectedCategory) +
        learnedCategories).distinctBy { it.lowercase() }.take(10)
    // LazyColumn has a variable number of non-video rows (empty-state text,
    // loading placeholders, and playlists). Compute the true first video index
    // instead of assuming a fixed offset; the old hard-coded -4 skipped the
    // first visible videos and prevented Home autoplay on a normal feed.
    val videoItemsStartIndex = (if (liveSurface) 1 else 0) +
        (if (message.isNotBlank() && mixedRows.isEmpty() && playlists.isEmpty()) 1 else 0) +
        (if (videos.isEmpty() && playlists.isEmpty() && loading) 1 else 0) +
        playlists.size
    var refreshing by remember { mutableStateOf(false) }
    var refreshMode by remember { mutableStateOf(false) }
    var downloadTarget by remember { mutableStateOf<FeedVideo?>(null) }
    var activePlayer by remember(interestOwner) { mutableStateOf<FeedVideo?>(null) }
    fun leaveVideoSurface() {
        activePlayer = null
        VideoPresentation.close()
        MobsterPlaybackService.stopForSurfaceChange()
    }
    var previousPlaybackOwner by remember { mutableStateOf(interestOwner) }
    LaunchedEffect(interestOwner) {
        if (previousPlaybackOwner != interestOwner) {
            previousPlaybackOwner = interestOwner
            leaveVideoSurface()
        }
    }
    LaunchedEffect(VideoPresentation.active) {
        if (VideoPresentation.active) activePlayer = null
    }
    // A visible inline card retains the video surface. When it leaves the
    // viewport or Home is covered, the service continues and the mini player
    // can attach without a second decoder or a competing PlayerView.
    androidx.compose.runtime.DisposableEffect(activePlayer?.url, homeScreenResumed) {
        val ownedUrl = activePlayer?.url?.takeIf { homeScreenResumed }
        if (ownedUrl != null) MobsterInlineVideoSurface.owner.value = ownedUrl
        onDispose {
            if (ownedUrl != null && MobsterInlineVideoSurface.owner.value == ownedUrl)
                MobsterInlineVideoSurface.owner.value = null
        }
    }
    // A source opened in Browser must not immediately auto-start again when Home regains focus.
    var suppressedAutoPlayUrl by remember { mutableStateOf("") }
    var retryScheduled by remember { mutableStateOf(false) }
    // Fetch one additional discovery page as soon as the first page is ready.
    // Further pages are requested from the scroll buffer, never from playback.
    var initialPagePrefetchStarted by remember { mutableStateOf(false) }
    var manuallyClosedVideo by remember { mutableStateOf("") }
    val suppressionRevision by MobsterCreatorSuppression.changes.collectAsState()
    val retentionOrder by rememberUpdatedState(displayKeys)
    // Only compact the settled generic Home list. Keyed LazyColumn rows keep
    // the viewport anchored; Discover retains its index-bound decoder window.
    LaunchedEffect(interestOwner,feedQuery,requestGeneration,homeScreenResumed,liveSurface) {
        if(liveSurface || !homeScreenResumed || !isGenericHomeDiscoveryQuery(feedQuery)) return@LaunchedEffect
        snapshotFlow {
            if(loading || listState.isScrollInProgress || activePlayer!=null ||
                VideoPresentation.active || MobsterPlaybackService.isPlaying ||
                showNativeRooms || showOpenDiscovery || communitySelection!=null) emptyList()
            else retiredHomePrefix(retentionOrder,listState.layoutInfo.visibleItemsInfo
                .mapNotNull { it.key as? String }.toSet())
        }.distinctUntilChanged().collect { prefix ->
            if(prefix.isEmpty() || loading || listState.isScrollInProgress ||
                activePlayer!=null || VideoPresentation.active || MobsterPlaybackService.isPlaying ||
                showNativeRooms || showOpenDiscovery || communitySelection!=null) return@collect
            val latest=retiredHomePrefix(retentionOrder,listState.layoutInfo.visibleItemsInfo
                .mapNotNull { it.key as? String }.toSet()).toHashSet()
            val remove=prefix.filter { it in latest }.toHashSet()
            val removedProvider=videos.filter { it.url in remove }
            val removedNative=nativeMedia.filter { it.reference in remove || "native:"+it.id in remove }
            if(removedProvider.isEmpty() && removedNative.isEmpty()) return@collect
            removedProvider.forEach { retired.retire(MobsterFeedIdentity.key(it.url)) }
            removedNative.forEach { retired.retire("native:"+it.id) }
            val rankKeys=removedProvider.map { it.url }.toSet()+removedNative.map { it.reference }
            videos=videos.filterNot { it.url in rankKeys }
            nativeMedia=nativeMedia.filterNot { it.reference in rankKeys }
            rankedKeys=rankedKeys.filterNot { it in rankKeys }
            exposedRankKeys.removeAll(rankKeys)
        }
    }
    LaunchedEffect(interestOwner, suppressionRevision, videos, feedQuery) {
        // Suppression is a recommendation preference, not a ban on explicit searches.
        if (feedQuery.isNotBlank()) return@LaunchedEffect
        val hidden = FeedEngagement.hiddenCreators(context)
        val filtered = videos.filterNot { isCreatorSuppressed(hidden, it.platform, it.uploader, it.channelId) }
        if (filtered.size != videos.size) {
            if (activePlayer?.let { isCreatorSuppressed(hidden, it.platform, it.uploader, it.channelId) } == true) {
                activePlayer = null
                if (!VideoPresentation.active) MobsterPlaybackService.stopForSurfaceChange()
            }
            videos = filtered
        }
    }
    // Recompute only local category labels. Existing rows and the scroll anchor
    // stay untouched; new pages use the current engagement profile.
    LaunchedEffect(navigationCache, interestOwner, homeScreenResumed, initialFeedQuery) {
        if (!homeScreenResumed || initialFeedQuery.isNotBlank()) return@LaunchedEffect
        val nativeOwner = MobsterSession.accountId.value
        val legacyOwner = FirebaseAuth.getInstance().currentUser?.uid
        while (true) {
            val categories = withContext(Dispatchers.IO) {
                runCatching {
                    ensureVidzapPython(context)
                    val profile = FeedEngagement.profile(context)
                    val candidates = org.json.JSONArray().apply {
                        if (feedQuery.isBlank()) videos.take(60).forEach { video ->
                            put(JSONObject().put("title", video.title))
                        }
                    }
                    val raw = Python.getInstance().getModule("feed_bridge")
                        .callAttr("home_interest_chips", profile.toString(), candidates.toString()).toString()
                    val array = org.json.JSONArray(raw)
                    (0 until minOf(array.length(), 8)).map { array.optString(it) }
                        .filter { it.length in 2..48 && it.none { char -> char.isISOControl() } }.distinct()
                }.getOrNull()
            }
            if (nativeOwner != MobsterSession.accountId.value ||
                legacyOwner != FirebaseAuth.getInstance().currentUser?.uid) return@LaunchedEffect
            if (categories != null && categories != learnedCategories) {
                learnedCategories = categories
            }
            delay(15_000L)
        }
    }

    val searchLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == android.app.Activity.RESULT_OK) {
            val payload = result.data?.getStringExtra(DiscoverySearchActivity.EXTRA_RESULTS_JSON).orEmpty()
            val term = result.data?.getStringExtra(DiscoverySearchActivity.EXTRA_RESULT_QUERY).orEmpty()
            val array = runCatching { org.json.JSONArray(payload) }.getOrNull()
            val returned = buildList {
                if (array != null) for (index in 0 until array.length()) {
                    val item = array.optJSONObject(index) ?: continue
                    val url = item.optString("url")
                    if (url.startsWith("https://") || url.startsWith("http://")) {
                        add(FeedVideo(item.optString("id", url), item.optString("title", "Video"),
                            url, item.optString("thumbnail"), item.optString("uploader"),
                            item.optInt("duration"), item.optString("platform", "Video"),
                            item.optLong("view_count"), item.optLong("like_count"),
                            item.optLong("channel_follower_count"), item.optString("channel_id"),
                            item.optString("channel_url"), item.optString("creator_avatar"), item.optString("source_url"),
                            item.optString("license"), item.optString("license_url"),
                            item.optBoolean("is_live"), item.optString("live_status"), item.optInt("width"), item.optInt("height")))
                    }
                }
            }.distinctBy { it.url }
            if (returned.isNotEmpty()) {
                retryScheduled = false
                refreshing = false
                refreshMode = false
                requestGeneration += 1
                loading = false
                videos = returned
                playlists = emptyList()
                page = 0
                hasMore = false
                feedQuery = term.trim()
                query = feedQuery
                message = "Search results"
                activePlayer = null
                manuallyClosedVideo = ""
                val saved = org.json.JSONArray().apply {
                    returned.forEach { item ->
                        put(JSONObject().put("id", item.id).put("title", item.title)
                            .put("url", item.url).put("thumbnail", item.thumbnail)
                            .put("uploader", item.uploader).put("duration", item.duration)
                                                .put("platform", item.platform).put("view_count", item.viewCount)
                            .put("like_count", item.likeCount).put("channel_follower_count", item.creatorFollowers)
                            .put("channel_id", item.channelId).put("channel_url", item.channelUrl)
                            .put("creator_avatar", item.creatorAvatar)
                            .put("source_url", item.sourceUrl).put("license", item.license)
                            .put("license_url", item.licenseUrl)
                            .put("is_live", item.isLive).put("live_status", item.liveStatus)
                            .put("width", item.width).put("height", item.height))
                    }
                }
                MobsterFeedOwner.capture().preferences(context, "mobster_discovery").edit()
                    .putString("last_query", feedQuery).putInt("last_page", 0)
                    .putString("feed_items", MobsterDiscoveryPageCache.safeRows(saved).toString()).apply()
                scope.launch { listState.scrollToItem(0) }
            }
        }
    }

    suspend fun load(
        search: String,
        requestedPage: Int = 0,
        append: Boolean = false,
        force: Boolean = false
    ) {
        if (loading && append && !force) return
        // Claim the loading slot before cache I/O so simultaneous scroll signals
        // cannot start duplicate requests for the same page.
        loading = true
        val requestId = if (append) requestGeneration else ++requestGeneration
        val requestOwner = MobsterFeedOwner.capture()
        fun ownerMatches(): Boolean = requestOwner.matchesCurrent()
        fun currentRequest(): Boolean = requestId == requestGeneration && ownerMatches()
        if (!append) {
            providerContinuation = "{}"
            retryScheduled = false
            initialPagePrefetchStarted = false
            if (!refreshMode) refreshing = false
            // A refresh or new query starts a new feed generation. Clear stale
            // MediaSources before the new page indices are registered.
            context.startService(
                Intent(context, MobsterPlaybackService::class.java)
                    .setAction(MobsterPlaybackService.ACTION_RESET_HOME_PRELOADS)
            )
            consecutiveEmptyPages = 0
            if (!refreshMode) playlists = emptyList()
        }
        var retryPage: Int? = null
        val prefs = requestOwner.preferences(context, if (navigationKey == "live") "mobster_live_discovery" else "mobster_discovery")
        val cacheKey = MobsterDiscoveryPageCache.homeKey(search,requestedPage)
        // Render the last successful page immediately, then revalidate it from the network.
        // A short TTL avoids treating cached discovery results as permanently fresh.
        run {
            val cached = if (liveSurface || force || append) null else withContext(Dispatchers.IO) {
                MobsterDiscoveryPageCache.readPage(prefs,cacheKey)
            }
            if (!currentRequest()) return
            if (cached != null) {
                runCatching {
                    val cachedJson = JSONObject(cached.payload)
                    if (cachedJson.optBoolean("ok")) {
                        val cachedArray = cachedJson.optJSONArray("videos")
                        val cachedVideos = buildList {
                            if (cachedArray != null) for (i in 0 until cachedArray.length()) {
                                val item = cachedArray.optJSONObject(i) ?: continue
                                val url = item.optString("url")
                                if (url.startsWith("https://") || url.startsWith("http://")) add(
                                    FeedVideo(item.optString("id", url), item.optString("title", "Video"),
                                        url, item.optString("thumbnail"), item.optString("uploader"),
                                        item.optInt("duration"), item.optString("platform", "Video"),
                                        item.optLong("view_count"), item.optLong("like_count"),
                                        item.optLong("channel_follower_count"), item.optString("channel_id"),
                                item.optString("channel_url"), item.optString("creator_avatar"), item.optString("source_url"),
                            item.optString("license"), item.optString("license_url"),
                                        item.optBoolean("is_live"), item.optString("live_status"), item.optInt("width"), item.optInt("height"))
                                )
                            }
                        }
                        val cachedPlaylistArray = cachedJson.optJSONArray("playlists")
                        val cachedPlaylists = buildList {
                            if (cachedPlaylistArray != null) for (i in 0 until cachedPlaylistArray.length()) {
                                val item = cachedPlaylistArray.optJSONObject(i) ?: continue
                                val url = item.optString("url")
                                if (url.startsWith("https://") || url.startsWith("http://")) add(
                                    FeedPlaylist(item.optString("id", url), item.optString("title", "Playlist"),
                                        url, item.optString("thumbnail"), item.optString("uploader"),
                                        item.optInt("playlist_count"), item.optString("platform", "YouTube"))
                                )
                            }
                        }
                        if (cachedPlaylists.isNotEmpty()) playlists = cachedPlaylists
                        if (cachedVideos.isNotEmpty() || cachedPlaylists.isNotEmpty()) {
                            snapshotStale = cached.isStale
                            videos = (if (append) {
                                if (refreshMode) cachedVideos + videos else videos + cachedVideos
                            } else cachedVideos).distinctBy { MobsterFeedIdentity.key(it.url) }
                            // Cached entries improve perceived speed but are not proof
                            // that the network refresh found new content.
                            page = requestedPage
                            hasMore = cachedJson.optBoolean("has_more", true)
                            message = "Showing saved discovery · updating feed…"
                        }
                    }
                }.onFailure { android.util.Log.w("MobsterFeed", "Ignoring invalid feed cache", it) }
            }
        }
        if (!currentRequest()) return
        message = if (videos.isEmpty()) "Finding videos across platforms…" else "Updating your feed…"
        val metricSurface = MobsterFeedMetrics.surface(navigationKey)
        val metricStart = MobsterFeedMetrics.now()
        val laneState = providerContinuation
        try {
            val raw = withContext(Dispatchers.IO) {
                ensureVidzapPython(context)
                scope.launch(Dispatchers.IO) {
                    runCatching { MobsterApi.refreshFollowingRecommendations(context) }
                        .onFailure { android.util.Log.w("MobsterFeed", "Following-based recommendations unavailable; using local ranking", it) }
                }
                if (FeedEngagement.hasPendingCloudRevocation(context)) {
                    scope.launch(Dispatchers.IO) {
                        runCatching { MobsterApi.retryCloudLearningRevocation(context) }
                            .onFailure { android.util.Log.w("MobsterFeed", "Pending cloud revocation retry failed", it) }
                    }
                } else if (FeedEngagement.shouldRefreshCloudSyncConsent(context)) {
                    scope.launch(Dispatchers.IO) {
                        runCatching { MobsterApi.refreshCloudLearningConsent(context) }
                            .onFailure { android.util.Log.w("MobsterFeed", "Optional consent refresh unavailable; continuing locally", it) }
                    }
                } else if (FeedEngagement.cloudLearningSyncEnabled(context) &&
                    FeedEngagement.shouldAttemptCloudModelSync(context)) {
                    scope.launch(Dispatchers.IO) {
                        runCatching { MobsterApi.syncRecommendationModel(context) }
                            .onFailure { android.util.Log.w("MobsterFeed", "Optional recommendation sync unavailable; continuing locally", it) }
                    }
                }
                // Cloud event delivery must not delay discovery's first result.
                // Ranking uses the locally available profile for this request.
                scope.launch(Dispatchers.IO) {
                    runCatching { MobsterCloudInteractions.awaitEngagementEvents() }
                        .onFailure { android.util.Log.w("MobsterFeed", "Engagement sync delayed; loading feed locally", it) }
                }
                val profile = FeedEngagement.profile(context)
                FeedEngagement.addSeenCandidates(profile, videos.map { it.url })
                val discoverySurface = if (liveSurface) "live" else "home"
                Python.getInstance().getModule("feed_bridge")
                    .callAttr("search_videos", search, 10, requestedPage, profile.toString(), discoverySurface, laneState).toString()
            }
            if (!currentRequest()) return
            val json = JSONObject(raw)
            json.optJSONObject("providerContinuation")?.let { providerContinuation = it.toString() }
            json.remove("providerContinuation")
            if (!json.optBoolean("ok")) MobsterFeedMetrics.record(metricSurface, MobsterFeedMetrics.Metric.PAGE_ERROR, 1)
            val creatorVideos = if (!append && search.isBlank()) {
                withContext(Dispatchers.IO) {
                    runCatching {
                        val uid = FirebaseAuth.getInstance().currentUser?.uid
                            ?: return@runCatching emptyList()
                        MobsterApi.discoverCreatorMedia(limit = 20, expectedUid = uid).first.map { item ->
                            FeedVideo(
                                id = "mobster_creator_${item.mediaId}",
                                title = item.title,
                                url = item.playbackUrl,
                                thumbnail = "",
                                uploader = item.creatorDisplayName.ifBlank { item.creatorUsername },
                                duration = 0,
                                platform = "Mobster",
                                channelId = item.creatorUsername
                            )
                        }
                    }.onFailure {
                        android.util.Log.w("MobsterFeed", "Creator video discovery unavailable", it)
                    }.getOrDefault(emptyList())
                }
            } else emptyList()
            // Creator discovery suspends too; a new feed generation may have started.
            if (!currentRequest()) return
            json.optJSONObject("adaptive_ranker")?.let { model ->
                FeedEngagement.saveAdaptiveRankerModel(context, model)
                if (FeedEngagement.cloudLearningSyncEnabled(context)) {
                    scope.launch(Dispatchers.IO) {
                        runCatching { if (ownerMatches()) MobsterApi.publishRecommendationModelIfPromoted(context, model) }
                            .onFailure { android.util.Log.w("MobsterFeed", "Optional recommendation upload failed", it) }
                    }
                }
            }
            page = requestedPage
            if (!json.optBoolean("ok")) {
                val canRotateDiscovery = isGenericHomeDiscoveryQuery(search)
                if (canRotateDiscovery) {
                    consecutiveEmptyPages = (consecutiveEmptyPages + 1).coerceAtMost(10)
                    hasMore = true
                    if (consecutiveEmptyPages >= 3) {
                        refreshing = false
                        refreshMode = false
                        hasMore = false
                        message = "No new videos yet. Pull to try again."
                    } else {
                        retryPage = requestedPage + 1
                        message = if (videos.isEmpty()) "Finding recommendations…" else "Finding more recommendations…"
                    }
                } else {
                    if (creatorVideos.isNotEmpty()) {
                        videos = creatorVideos
                        message = "Creator videos"
                    }
                    hasMore = false
                    if (refreshMode) {
                        refreshing = false
                        refreshMode = false
                    }
                    if (videos.isEmpty()) message = "Recommendations are temporarily unavailable. Pull to retry."
                }
            } else {
                val found = parseDiscoveryVideos(json).filter { !liveSurface || (it.isLive && it.liveStatus !in setOf("is_upcoming","was_live","post_live","not_live")) }
                // Render provider results immediately. Account statistics are useful
                // decoration, not a prerequisite for showing or starting the video.
                val enrichedFound = found
                val playlistArray = json.optJSONArray("playlists")
                val foundPlaylists = buildList {
                    if (playlistArray != null) for (i in 0 until playlistArray.length()) {
                        val item = playlistArray.optJSONObject(i) ?: continue
                        val url = item.optString("url")
                        if (url.startsWith("https://") || url.startsWith("http://")) add(
                            FeedPlaylist(item.optString("id", url), item.optString("title", "Playlist"),
                                url, item.optString("thumbnail"), item.optString("uploader"),
                                item.optInt("playlist_count"), item.optString("platform", "YouTube"))
                        )
                    }
                }
                if (!append && !refreshMode) playlists = if (liveSurface) emptyList() else foundPlaylists
                val oldKeys = if (refreshMode) videos.mapTo(HashSet()) { MobsterFeedIdentity.key(it.url) } else emptySet()
                val existingRows = if (append && !refreshMode) videos else emptyList()
                val merged = MobsterFeedIdentity.merge(existingRows, enrichedFound.filterNot {
                    MobsterFeedIdentity.key(it.url) in oldKeys || (append && MobsterFeedIdentity.key(it.url) in retired)
                }) { MobsterFeedIdentity.key(it.url) }
                // Creator uploads are added only to the live in-memory feed. Signed URLs
                // are deliberately excluded from persistent discovery caches.
                val renderedFeed = MobsterFeedIdentity.merge(merged, creatorVideos.filterNot {
                    MobsterFeedIdentity.key(it.url) in oldKeys || (append && MobsterFeedIdentity.key(it.url) in retired)
                }) { MobsterFeedIdentity.key(it.url) }
                val addedCount = renderedFeed.size - existingRows.size
                MobsterFeedMetrics.page(metricSurface, append, metricStart, addedCount.coerceAtLeast(0))
                MobsterFeedMetrics.heap(metricSurface)
                val canRotateDiscovery = isGenericHomeDiscoveryQuery(search)
                if (addedCount <= 0 && (canRotateDiscovery || json.optBoolean("has_more", false))) {
                    // Generic Home discovery keeps rotating regional/topic lanes when
                    // a provider repeats results. Do not falsely end the feed after 3 pages.
                    consecutiveEmptyPages = (consecutiveEmptyPages + 1).coerceAtMost(10)
                    hasMore = true
                    if (consecutiveEmptyPages >= 3) {
                        refreshing = false
                        refreshMode = false
                        hasMore = false
                        message = "No new videos yet. Pull to try again."
                    } else {
                        retryPage = requestedPage + 1
                        message = if (videos.isEmpty()) "Searching more video sources…" else "Finding more videos…"
                    }
                } else {
                    if (addedCount > 0) consecutiveEmptyPages = 0
                    hasMore = json.optBoolean("has_more", false) || canRotateDiscovery
                    // An empty refresh must never erase the last usable feed.
                    if (!refreshMode || addedCount > 0) {
                        videos = renderedFeed
                        if (refreshMode) playlists = if (liveSurface) emptyList() else foundPlaylists
                    }
                    val enrichmentToken = accountToken
                    val youtubeItems = found.filter { it.platform.contains("youtube", true) }
                    if (enrichmentToken != null && youtubeItems.isNotEmpty()) {
                        scope.launch {
                            val urls = youtubeItems.map { it.url }
                            val channelIds = youtubeItems.map { it.channelId }
                            val counts = runCatching {
                                YouTubeAccountClient.loadLikeCounts(enrichmentToken, urls)
                            }.onFailure {
                                android.util.Log.w("MobsterFeed", "Unable to refresh YouTube like counts", it)
                            }.getOrDefault(emptyMap())
                            val subscriberCounts = runCatching {
                                YouTubeAccountClient.loadSubscriberCounts(enrichmentToken, channelIds)
                            }.onFailure {
                                android.util.Log.w("MobsterFeed", "Unable to refresh YouTube subscriber counts", it)
                            }.getOrDefault(emptyMap())
                            if (currentRequest() && accountToken == enrichmentToken) {
                                val enrichedByUrl = youtubeItems.associate { item ->
                                    val id = YouTubeAccountClient.videoIdFromUrl(item.url)
                                    item.url to item.copy(
                                        likeCount = counts[id] ?: item.likeCount,
                                        creatorFollowers = subscriberCounts[item.channelId] ?: item.creatorFollowers
                                    )
                                }
                                videos = videos.map { current -> enrichedByUrl[current.url] ?: current }
                            }
                        }
                    }
                    if (refreshMode && addedCount > 0) {
                        refreshing = false
                        refreshMode = false
                    }
                    if (addedCount > 0) snapshotStale = false
                    page = requestedPage
                    val durableItems = org.json.JSONArray().apply {
                        videos.asReversed().asSequence().filter {
                            !it.isLive && MobsterFeedRestore.publicPage(it.url)
                        }.take(64).toList().asReversed().forEach { item ->
                            put(JSONObject().put("id", item.id).put("title", item.title)
                                .put("url", item.url).put("thumbnail", item.thumbnail)
                                .put("uploader", item.uploader).put("duration", item.duration)
                                                            .put("platform", item.platform).put("view_count", item.viewCount)
                                .put("like_count", item.likeCount).put("channel_follower_count", item.creatorFollowers)
                                .put("channel_id", item.channelId).put("channel_url", item.channelUrl)
                                .put("creator_avatar", item.creatorAvatar)
                            .put("source_url", item.sourceUrl).put("license", item.license)
                            .put("license_url", item.licenseUrl)
                            .put("is_live", item.isLive).put("live_status", item.liveStatus)
                            .put("width", item.width).put("height", item.height))
                        }
                    }
                    prefs.edit().putString("last_query", search).putInt("last_page", requestedPage)
                        .putString("feed_items", MobsterDiscoveryPageCache.safeRows(durableItems).toString()).apply()
                    MobsterDiscoveryPageCache.write(prefs,cacheKey,"feed_cache_",if(liveSurface) null else json)
                    message = if (videos.isEmpty()) {
                        "No recommendations available right now. Pull to retry."
                    } else {
                        "Recommended for you"
                    }
                }
            }
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            MobsterFeedMetrics.record(metricSurface, MobsterFeedMetrics.Metric.PAGE_CANCELLED, 1)
            throw cancelled
        } catch (error: Exception) {
            MobsterFeedMetrics.record(metricSurface, MobsterFeedMetrics.Metric.PAGE_ERROR, 1)
            if (currentRequest()) {
                if ((isGenericHomeDiscoveryQuery(search) || liveSurface) && isTransientHomeDiscoveryFailure(error)) {
                    consecutiveEmptyPages = (consecutiveEmptyPages + 1).coerceAtMost(10)
                    if (consecutiveEmptyPages < 3) {
                        retryPage = requestedPage
                        hasMore = true
                        message = if (videos.isEmpty()) "Connection interrupted · retrying discovery…" else "Connection interrupted · finding more videos…"
                    } else {
                        hasMore = false
                        if (refreshMode) {
                            refreshing = false
                            refreshMode = false
                        }
                        message = "Couldn't connect to video sources. Pull to try again."
                    }
                } else {
                    message = if (videos.isEmpty()) {
                        "Recommendations are temporarily unavailable. Pull to retry."
                    } else {
                        "Couldn't load more recommendations. Try again shortly."
                    }
                    if (append) page = requestedPage - 1
                }
            }
            android.util.Log.e("MobsterFeed", "Feed load failed", error)
        } finally {
            // Music discovery belongs to the dedicated music surface. Do not inject a
            // fixed "music performances" query into every Home refresh.
            if (currentRequest()) {
                loading = false
                if (retryPage != null) {
                    val nextPage = retryPage
                    retryScheduled = true
                    val backoffMs = (350L * (1L shl consecutiveEmptyPages.coerceIn(0, 6)))
                        .coerceAtMost(30_000L)
                    scope.launch {
                        delay(backoffMs)
                        if (currentRequest()) {
                            retryScheduled = false
                            if (!loading && homeScreenResumed && !showNativeRooms && !showOpenDiscovery && communitySelection==null) load(search, nextPage, true)
                            else if (!loading) {
                                // Restore the exact retry boundary when this surface resumes.
                                page = nextPage - 1
                                initialPagePrefetchStarted = false
                                // Do not leave pull-to-refresh active while the surface is hidden.
                                refreshing = false
                                refreshMode = false
                            }
                        }
                    }
                } else if (refreshMode) {
                    refreshing = false
                    refreshMode = false
                }
            }
        }
    }

    // Keep the visible list while a new generation is fetched. Replace it only
    // with a nonempty, deduplicated page of unseen media.
    fun refreshHomeFeed() {
        if (refreshing) return
        nativeRefresh++
        navigationCache?.clearMemory("native-home")
        refreshing = true
        refreshMode = true
        requestGeneration += 1
        if (liveSurface) { videos=emptyList(); playlists=emptyList() }
        val nextLane = if (isGenericHomeDiscoveryQuery(feedQuery) && videos.isNotEmpty())
            (page.coerceIn(0, MobsterFeedDiskStore.MAX_PAGE) + 1) % (MobsterFeedDiskStore.MAX_PAGE + 1)
        else 0
        // Keep the last usable checkpoint during refresh, including on failure.
        scope.launch {
            consecutiveEmptyPages = 0
            retryScheduled = false
            initialPagePrefetchStarted = false
            hasMore = true
            feedQuery = feedQuery.ifBlank { query }
            message = "Refreshing your feed…"
            activePlayer = null
            if (!VideoPresentation.active) MobsterPlaybackService.stopForSurfaceChange()
            listState.scrollToItem(0)
            try {
                load(feedQuery, nextLane, append = false, force = true)
            } finally {
                if (!retryScheduled && refreshMode) {
                    refreshing = false
                    refreshMode = false
                }
            }
        }
    }

    LaunchedEffect(Unit) {
        if (memorySnapshot != null) return@LaunchedEffect
        if (diskSnapshot != null) {
            if (!diskSnapshot.isStale && videos.isNotEmpty()) return@LaunchedEffect
            val next = (diskSnapshot.page + 1).coerceAtMost(MobsterFeedDiskStore.MAX_PAGE)
            // Disk snapshots have no signed session or cursor. Refresh discovery
            // from a fresh lane, retaining visible rows while loading.
            load(initialFeedQuery, next, append = true, force = true)
            return@LaunchedEffect
        }
        if (initialFeedQuery.isNotBlank()) {
            query = initialFeedQuery
            feedQuery = initialFeedQuery
            page = 0
            hasMore = true
            loading = true
            load(initialFeedQuery, 0, append = false, force = true)
            return@LaunchedEffect
        }
        val prefs = MobsterFeedOwner.capture().preferences(context, "mobster_discovery")
        val restored = withContext(Dispatchers.IO) {
            runCatching {
                val array = MobsterDiscoveryPageCache.safeRows(org.json.JSONArray(prefs.getString("feed_items", "[]")))
                buildList {
                    for (i in 0 until array.length()) {
                        val item = array.optJSONObject(i) ?: continue
                        val url = item.optString("url")
                        if (url.startsWith("https://") || url.startsWith("http://")) add(
                            FeedVideo(item.optString("id", url), item.optString("title", "Video"),
                                url, item.optString("thumbnail"), item.optString("uploader"),
                                item.optInt("duration"), item.optString("platform", "Video"),
                                item.optLong("view_count"), item.optLong("like_count"),
                                item.optLong("channel_follower_count"),
                            item.optString("channel_id"), item.optString("channel_url"),
                            item.optString("creator_avatar"), item.optString("source_url"),
                            item.optString("license"), item.optString("license_url"),
                            item.optBoolean("is_live"), item.optString("live_status"), item.optInt("width"), item.optInt("height")
                        ))
                    }
                }
            }.getOrElse { emptyList() }
        }
        val savedQuery = (prefs.getString("last_query", "") ?: "").takeUnless {
            it.equals("popular videos", true) || it.equals("trending videos", true) ||
                it.startsWith("trending videos in ", true) ||
                it.startsWith("popular entertainment videos in ", true)
        }.orEmpty()
        val savedPage = prefs.getInt("last_page", -1)
        if (restored.isNotEmpty() && savedPage >= 0) {
            videos = restored.distinctBy { MobsterFeedIdentity.key(it.url) }
            feedQuery = savedQuery
            page = savedPage
            message = "Restored your feed · finding new videos…"
        }
        loading = false

        val isFirstDiscovery = restored.isEmpty() &&
            !prefs.getBoolean("cold_start_recommendations_initialized", false)
        if (isFirstDiscovery) {
            prefs.edit().putBoolean("cold_start_recommendations_initialized", true).apply()
            query = ""
            feedQuery = ""
            page = 0
            hasMore = true
            load("", 0, false)
            return@LaunchedEffect
        }

        val nextDiscoveryPage = if (restored.isNotEmpty() && savedPage >= 0) {
            maxOf(prefs.getInt("home_refresh_seed", 0), savedPage) + 1
        } else {
            0
        }
        prefs.edit().putInt("home_refresh_seed", nextDiscoveryPage).apply()
        // Keep the last feed visible while requesting a genuinely new discovery
        // lane on every fresh Home entry, rather than replaying the same cached page.
        page = nextDiscoveryPage
        load(savedQuery, nextDiscoveryPage, append = restored.isNotEmpty())
    }

    // Warm only nearby static posters; live manifests remain on-demand.
    MobsterArtworkLookahead(homeScreenResumed && !liveSurface, requestGeneration, 640, 360) {
        val last=listState.layoutInfo.visibleItemsInfo.asReversed().firstNotNullOfOrNull { info ->
            (info.key as? String)?.let { displayKeys.indexOf(it).takeIf { index -> index>=0 } }
        } ?: -1
        if(last<0) emptyList() else MobsterArtworkBudget.upcoming(last,displayKeys.size,
            if(playbackTuning.fastNetwork) 4 else 2).mapNotNull { index ->
            displayVideoRows[displayKeys[index]]?.first?.takeUnless { MobsterCommunityMedia.isReference(it.url) }?.thumbnail
        }
    }

    // Resolve the active player's immediate successor only. Scrolling without
    // selecting playback never initiates speculative stream resolution.
    val speculativePauseUntil by MobsterInstantPlaybackEngine.speculativePauseUntil.collectAsState()
    LaunchedEffect(playbackRows, activePlayer, playbackTuning.preloadDepth, homeScreenResumed, initialFeedQuery, requestGeneration, speculativePauseUntil) {
        if (activePlayer == null) return@LaunchedEffect
        if (!homeScreenResumed) {
            activePlayer?.let { MobsterPlaybackService.retainHomeSuccessor(it.url,null) }
            return@LaunchedEffect
        }
        val remaining = speculativePauseUntil - android.os.SystemClock.elapsedRealtime()
        if (remaining > 0L) kotlinx.coroutines.delay(remaining)
        if (MobsterInstantPlaybackEngine.speculationPaused()) return@LaunchedEffect
        // A live room has no future segments to warm. Let visible posters load
        // normally and resolve its stream only after the user opens it.
        if (!homeScreenResumed || initialFeedQuery.equals("Live videos", true) ||
            !MobsterArtworkBudget.allowsPrefetch(context)) {
            activePlayer?.let { MobsterPlaybackService.retainHomeSuccessor(it.url,null) }
            return@LaunchedEffect
        }
        val activeIndex = activePlayer?.let { active -> playbackRows.indexOfFirst { it.url == active.url } } ?: -1
        if (activeIndex < 0) return@LaunchedEffect
        val preloadOwner = MobsterFeedOwner.capture()
        val preloadGeneration = requestGeneration
        val activeUrl = playbackRows[activeIndex].url
        val firstIndex = activeIndex + 1
        val candidates = (firstIndex until minOf(playbackRows.size, firstIndex + 1))
            .mapNotNull { index -> playbackRows.getOrNull(index)?.takeUnless {
                it.isLive || MobsterCommunityMedia.isReference(it.url) || MobsterPlaybackRouter.youtubeVideoId(it.url) != null
            }?.let { index to it } }
        // A re-ranked successor at the same index must evict the old warm source.
        MobsterPlaybackService.retainHomeSuccessor(activeUrl,candidates.firstOrNull()?.second?.url)
        kotlinx.coroutines.coroutineScope {
            candidates.map { (candidateIndex, candidate) ->
                async {
                    try {
                        val headers = JSONObject().apply {
                            put("referer", candidate.url)
                            put("user-agent", runCatching {
                                android.webkit.WebSettings.getDefaultUserAgent(context)
                            }.getOrDefault(""))
                        }.toString()
                        val payload = PlaybackStreamResolver.resolve(context, candidate.url, headers)
                        kotlinx.coroutines.currentCoroutineContext().ensureActive()
                        if (!MobsterInstantPlaybackEngine.speculationPaused() && preloadOwner.matchesCurrent() && preloadGeneration == requestGeneration &&
                            homeScreenResumed && activePlayer?.url == activeUrl &&
                            playbackRows.getOrNull(candidateIndex)?.url == candidate.url) {
                            MobsterPlaybackService.submitHomePreload(activeUrl, candidate.url,
                                candidate.title, payload, candidateIndex, activeIndex)
                        }
                    } catch (cancelled: kotlinx.coroutines.CancellationException) {
                        throw cancelled
                    } catch (error: Exception) {
                        android.util.Log.d("MobsterPreload", "Upcoming feed item resolution deferred", error)
                    }
                }
            }.forEach { it.await() }
        }
    }

    var handledReselect by remember { mutableIntStateOf(homeReselectKey) }
    LaunchedEffect(homeReselectKey) {
        if (homeReselectKey != handledReselect) {
            handledReselect = homeReselectKey
            val alreadyAtTop = listState.firstVisibleItemIndex == 0 &&
                listState.firstVisibleItemScrollOffset == 0
            if (alreadyAtTop) refreshHomeFeed()
            else listState.animateScrollToItem(0)
        }
    }

    fun openWebSearch(term: String) {
        val value = term.trim()
        if (value.isBlank()) return
        leaveVideoSurface()
        val candidate = if (value.startsWith("http://", true) || value.startsWith("https://", true)) value else "https://$value"
        val parsed = runCatching { Uri.parse(candidate) }.getOrNull()
        val host = parsed?.host.orEmpty()
        val isDirectUrl = parsed != null &&
            (parsed.scheme.equals("http", true) || parsed.scheme.equals("https", true)) &&
            android.util.Patterns.WEB_URL.matcher(host).matches() && !value.any { it.isWhitespace() }
        if (isDirectUrl) {
            context.startActivity(Intent(context, BrowserActivity::class.java).apply {
                putExtra(BrowserActivity.EXTRA_START_URL, candidate)
            })
        } else {
            context.startActivity(DiscoverySearchActivity.createIntent(context, value, "Web"))
        }
    }

    fun submitFeedSearch(term: String) {
        val value = term.trim()
        if (value.isBlank()) return
        leaveVideoSurface()
        val candidateAddress = if (value.startsWith("http://", true) || value.startsWith("https://", true)) {
            value
        } else {
            "https://$value"
        }
        val parsed = runCatching { Uri.parse(candidateAddress) }.getOrNull()
        val host = parsed?.host.orEmpty().lowercase().removePrefix("www.")
        val validDomain = Regex("^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$")
            .matches(host)
        val isAddress = parsed != null &&
            (parsed.scheme.equals("https", true) || parsed.scheme.equals("http", true)) &&
            validDomain && !value.any { it.isWhitespace() }
        if (isAddress) {
            if (isDirectMediaPageUrl(candidateAddress)) {
                context.startActivity(Intent(context, SearchActivity::class.java).apply {
                    putExtra(SearchActivity.EXTRA_ANALYZE_URL, candidateAddress)
                })
            } else {
                context.startActivity(Intent(context, BrowserActivity::class.java).apply {
                    putExtra(BrowserActivity.EXTRA_START_URL, candidateAddress)
                })
            }
        } else {
            searchLauncher.launch(DiscoverySearchActivity.createIntent(context, value))
        }
    }

    // Home feed playback is opt-in: scrolling only observes which card is
    // centred so an explicitly started inline player can be stopped when it
    // leaves the active position. Visibility never starts playback.
    LaunchedEffect(listState, mixedRows, videoItemsStartIndex, homeScreenResumed, liveSurface) {
        if (liveSurface || !homeScreenResumed) {
            // Release the inline composition, cancelling any unresolved source.
            // A deliberate native fullscreen/mini-player handoff keeps the
            // service session; Search explicitly stops it at its own boundary.
            activePlayer = null
            return@LaunchedEffect
        }
        snapshotFlow {
            val layout = listState.layoutInfo
            val center = (layout.viewportStartOffset + layout.viewportEndOffset) / 2
            layout.visibleItemsInfo.mapNotNull { info ->
                val video = (info.key as? String)?.let(displayVideoRows::get)?.first ?: return@mapNotNull null
                video to abs((info.offset + info.size / 2) - center)
            }.minByOrNull { it.second }?.first
        }.distinctUntilChanged().debounce(180).collect { candidate ->
            if (!homeScreenResumed) return@collect
            val playing = activePlayer
            // On returning from Search/another Activity, the LazyColumn can
            // briefly report no visible candidate before its first layout pass.
            // Treat that as a transient layout gap, not as a request to destroy
            // the still-playing service session.
            if (playing != null && candidate != null &&
                    (candidate.url != playing.url || candidate.url == suppressedAutoPlayUrl)) {
                // Leave the native service playing; its mini player takes over
                // as the inline card leaves the viewport.
                activePlayer = null
            }
        }
    }

    LaunchedEffect(listState, mixedRows, feedQuery, videoItemsStartIndex, liveSurface) {
        var previouslyVisible = emptySet<String>()
        snapshotFlow { listState.layoutInfo.visibleItemsInfo.mapNotNull { info ->
            (info.key as? String)?.let(displayVideoRows::get)?.first?.let { video -> playbackRows.indexOf(video) to video }
        } }.collect { visible ->
            val currentUrls = visible.map { it.second.url }.toSet()
            visible.forEach { (position, video) ->
                FeedEngagement.record(context, "impression", video.url, video.title,
                    video.uploader, video.platform, feedQuery,
                    duration = video.duration.toLong(), surface = if (liveSurface) "live" else "home", position = position)
            }
            (previouslyVisible - currentUrls).forEach { url ->
                playbackRows.firstOrNull { it.url == url }?.let { departed ->
                    if (!FeedEngagement.wasWatched(context, departed.url)) {
                        FeedEngagement.record(context, "swipe_away", departed.url, departed.title,
                            departed.uploader, departed.platform, feedQuery,
                            duration = departed.duration.toLong(), surface = if (liveSurface) "live" else "home",
                            position = playbackRows.indexOfFirst { it.url == departed.url })
                    }
                }
            }
            previouslyVisible = currentUrls
        }
    }

    // One viewport sampler: static impressions and bounded dwell, never watch time.
    val staticRows by rememberUpdatedState(displayVideoRows)
    val audioPlaying by MobsterPlaybackService.musicSessionActive.collectAsState()
    LaunchedEffect(listState,feedQuery,homeScreenResumed,liveSurface,interestOwner,activePlayer,VideoPresentation.active,audioPlaying,communitySelection!=null) {
        if(liveSurface || !homeScreenResumed || communitySelection!=null || VideoPresentation.active) return@LaunchedEffect
        val evidenceOwner=MobsterFeedOwner.capture()
        val meter=StaticPostEvidence()
        var previous=emptySet<String>()
        while(evidenceOwner.matchesCurrent()) {
            val layout=listState.layoutInfo
            val visible=layout.visibleItemsInfo.mapNotNull { info ->
                val post=staticRows[info.key as? String]?.second?.takeIf { it.public && it.kind in setOf("image","text","audio") }
                    ?: return@mapNotNull null
                val viewport=(layout.viewportEndOffset-layout.viewportStartOffset).coerceAtLeast(0)
                val pixels=(minOf(info.offset+info.size,layout.viewportEndOffset)-
                    maxOf(info.offset,layout.viewportStartOffset)).coerceAtLeast(0)
                if(viewport>0 && info.size>0 && pixels*2>=minOf(info.size,viewport))
                    Triple(info.index,post,pixels) else null
            }
            visible.filter { it.second.id !in previous }.forEach { (position,post,_) ->
                FeedEngagement.record(context,"impression",post.reference,post.title,post.creator,
                    "Mobster",feedQuery,surface="home",position=position,mediaType=post.kind)
            }
            previous=visible.map { it.second.id }.toSet()
            val focused=visible.maxByOrNull { it.third }?.takeIf {
                it.second.kind in setOf("image","text") && !listState.isScrollInProgress &&
                    activePlayer==null && !VideoPresentation.active && !audioPlaying
            }
            val seconds=meter.sample(SystemClock.elapsedRealtime(),focused?.second?.id)
            if(seconds!=null && focused!=null) {
                val (position,post,_)=focused
                FeedEngagement.record(context,post.kind+"_view_duration",post.reference,post.title,post.creator,
                    "Mobster",value=seconds,surface="home",position=position,mediaType=post.kind)
                evidenceOwner.native?.let { owner -> scope.launch { post.reportStaticView(owner,"home",seconds,position) } }
            }
            delay(1000)
        }
    }

    // Use one stable collector. Changing loading or page cannot cancel the
    // request that is currently populating the buffer.
    communitySelection?.let { (selected,entries) ->
        key(selected) {
            val viewerOwner=remember { interestOwner }
            MobsterCommunitySwipeViewer(viewerOwner,entries,selected,onClose={communitySelection=null})
        }
    }
    if (showNativeRooms) {
        MobsterNativeLiveDiscovery(onDismiss = { showNativeRooms = false; communityRoom = null }, initialRoom = communityRoom)
    }
    if (showOpenDiscovery) {
        MobsterOpenVideoDiscovery(
            source = if (liveSurface) MobsterProviderFeedApi.Source.LIVE_VIDEO else MobsterProviderFeedApi.Source.HOME_VIDEO,
            initialQuery = if (liveSurface) "" else feedQuery.take(100),
            onDismiss = { showOpenDiscovery = false }
        )
    }
    LaunchedEffect(listState) {
        snapshotFlow {
            val layout = listState.layoutInfo
            val last = layout.visibleItemsInfo.lastOrNull()?.index ?: -1
            val nearTail = MobsterFeedLookahead.needsPage(layout.totalItemsCount, last,
                if (liveSurface) MobsterFeedLookahead.LIVE else MobsterFeedLookahead.HOME)
            if (homeScreenResumed && !showNativeRooms && !showOpenDiscovery && communitySelection==null && !loading && !retryScheduled && hasMore &&
                videos.isNotEmpty() && (!initialPagePrefetchStarted || nearTail))
                Triple(requestGeneration, feedQuery, page + 1) else null
        }.filterNotNull().distinctUntilChanged().collect { (generation, search, next) ->
            if (generation == requestGeneration && homeScreenResumed && !showNativeRooms && !showOpenDiscovery && communitySelection==null && !loading && !retryScheduled) {
                initialPagePrefetchStarted = true
                load(search, next, append = true)
            }
        }
    }

    val providerOwner by MobsterSession.accountId.collectAsState()
    val primaryProviderRows = rememberPrimaryProviderRows(
        providerOwner, if (liveSurface) "live" else "home", feedQuery,
        requestGeneration, homeScreenResumed && !liveSurface && !showNativeRooms && !showOpenDiscovery && communitySelection==null && !loading
    )
    val visibleProviderRows = primaryProviderRows.filterNot { row ->
        videos.any { MobsterFeedIdentity.key(it.url) == MobsterFeedIdentity.key(row.sourcePage) }
    }
    fun openPrimarySource(url: String) {
        leaveVideoSurface()
        openPrimaryProviderSource(context,url)
    }

    val pullRefreshState = rememberPullRefreshState(
        refreshing = refreshing,
        onRefresh = { refreshHomeFeed() }
    )
    Box(modifier.fillMaxSize().pullRefresh(pullRefreshState)) {
    Column(Modifier.fillMaxSize()) {
        // Keep the category strip accessible while scrolling; only the
        // branded toolbar collapses. This mirrors the supplied feed references.
        Surface(color = MaterialTheme.colorScheme.background) {
            Column {
                AnimatedVisibility(
                    visible = discoveryHeaderVisible,
                    enter = androidx.compose.animation.expandVertically() + fadeIn(),
                    exit = androidx.compose.animation.shrinkVertically() + fadeOut()
                ) {
                Row(
                    modifier = Modifier.fillMaxWidth().heightIn(min = 56.dp)
                        .padding(start = 16.dp, end = 8.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    if (liveSurface && onBackFromCommunity != null) {
                        IconButton(onClick = onBackFromCommunity) { Icon(Icons.Outlined.ArrowBack, "Back") }
                    }
                    Text(
                        if (liveSurface) "Community" else "Mobster",
                        modifier = Modifier.weight(1f),
                        style = MaterialTheme.typography.titleLarge.copy(fontSize = 21.sp),
                        fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onSurface
                    )
                    if (!liveSurface && onOpenCommunity != null) IconButton(onClick = {
                        leaveVideoSurface()
                        onOpenCommunity()
                    }) {
                        Icon(Icons.Outlined.Groups, contentDescription = "Community")
                    }
                    if (!liveSurface) IconButton(onClick = onSearch) {
                        Icon(Icons.Outlined.Search, contentDescription = "Search")
                    }
                    if (!liveSurface && MobsterSocial.messages) IconButton(onClick = { MobsterSocial.chat() }) {
                        Icon(androidx.compose.material.icons.Icons.Outlined.Email, "Messages")
                    }
                    IconButton(onClick = onOpenNotifications) {
                        androidx.compose.material3.BadgedBox(badge = {
                            unreadCount?.takeIf { it>0 }?.let { count ->
                                androidx.compose.material3.Badge { Text(if(count>=100) "99+" else count.toString()) }
                            }
                        }) {
                            Icon(Icons.Outlined.Notifications, contentDescription = "Notifications")
                        }
                    }
                }
                }
                if (initialFeedQuery.isBlank()) {
                    Row(
                        Modifier.fillMaxWidth().horizontalScroll(rememberScrollState())
                            .padding(start = 16.dp, end = 12.dp, bottom = 12.dp, top = 3.dp),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        feedCategories.forEach { category ->
                            val term = if (category == "For you") "" else category
                            val selected = feedQuery.equals(term, ignoreCase = true)
                            Surface(
                                onClick = {
                                    if (!selected) {
                                        requestGeneration++
                                        activePlayer = null
                                        if (!VideoPresentation.active) MobsterPlaybackService.stopForSurfaceChange()
                                        navigationCache?.clear(navigationKey)
                                        query = term
                                        feedQuery = term
                                        videos = emptyList()
                                        playlists = emptyList()
                                        page = 0
                                        hasMore = true
                                        loading = true
                                        refreshing = false
                                        refreshMode = false
                                        message = "Finding videos…"
                                        scope.launch {
                                            if (feedQuery == term) {
                                                listState.scrollToItem(0)
                                                if (feedQuery == term) load(term, 0, false)
                                            }
                                        }
                                    }
                                },
                                shape = RoundedCornerShape(10.dp),
                                color = if (selected) MaterialTheme.colorScheme.primary.copy(alpha = .16f)
                                    else MaterialTheme.colorScheme.surfaceVariant
                            ) {
                                Text(category, Modifier.padding(horizontal = 11.dp, vertical = 7.dp),
                                    color = if (selected) MaterialTheme.colorScheme.primary
                                        else MaterialTheme.colorScheme.onSurface,
                                    style = MaterialTheme.typography.labelMedium.copy(fontSize = 12.sp),
                                    maxLines = 1)
                            }
                        }
                    }
                }
            }
        }
    LazyColumn(
        modifier = Modifier.weight(1f).fillMaxWidth(),
        state = listState,
        contentPadding = androidx.compose.foundation.layout.PaddingValues(
            start = 0.dp, top = 0.dp, end = 0.dp, bottom = MobsterSpacing.xl + musicTailClearance
        ),
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)
    ) {
        if (!liveSurface && MobsterSocial.stories && isGenericHomeDiscoveryQuery(feedQuery)) {
            item(key="temporary-stories") { interestOwner?.let { StoryTray(it) } }
        }
        if (liveSurface) item(key = "community-native-live") {
            Row(Modifier.fillMaxWidth().padding(horizontal=12.dp),
                verticalAlignment=Alignment.CenterVertically) {
                Text("Live now",Modifier.weight(1f),style=MaterialTheme.typography.titleMedium)
                TextButton(onClick={ leaveVideoSurface(); communityRoom=null; showNativeRooms=true }) { Text("Rooms") }
                TextButton(onClick={ leaveVideoSurface(); showOpenDiscovery=true }) { Text("Sources") }
            }
            if (communityLoading && communityRooms.isEmpty()) androidx.compose.material3.LinearProgressIndicator(Modifier.fillMaxWidth())
            if (communityError || (communityNoGrowth>=3 && communityNext!=null)) {
                TextButton(onClick={
                    communityNoGrowth=0
                    if (communityError || !communityLoaded) communityRetry++
                },enabled=!communityLoading) { Text("Retry native rooms") }
            }
        }
        if (message.isNotBlank() && displayKeys.isEmpty() && playlists.isEmpty()) {
            item {
                Text(message, style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        if (displayKeys.isEmpty() && playlists.isEmpty() && loading) {
            items(1, key = { "initial-skeleton-$it" }) { FeedSkeletonCard() }
        }
        items(if (liveSurface) emptyList() else playlists, key = { "playlist:${it.url}" }) { playlist ->
            Card(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = MobsterSpacing.md)
                    .clickable {
                        leaveVideoSurface()
                        context.startActivity(Intent(context, SearchActivity::class.java).apply {
                            putExtra(SearchActivity.EXTRA_ANALYZE_URL, playlist.url)
                            putExtra(SearchActivity.EXTRA_TITLE, playlist.title)
                        })
                    },
                shape = RoundedCornerShape(MobsterCorners.card),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.background)
            ) {
                Row(Modifier.fillMaxWidth().padding(MobsterSpacing.sm),
                    horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm),
                    verticalAlignment = Alignment.CenterVertically) {
                    AsyncImage(model = playlist.thumbnail.ifBlank { null }, contentDescription = playlist.title,
                        modifier = Modifier.size(width = 124.dp, height = 84.dp),
                        contentScale = ContentScale.Crop)
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Text(playlist.title, style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
        }
        items(displayKeys, key = { it }) { rowKey ->
            val room = displayRoomRows[rowKey]
            if (room != null) {
                val canWatch = interestOwner!=null && homeScreenResumed && MobsterLivePlayback.configured &&
                    room.viewerAccess && room.status(communityClock,communityWall)=="Live at last check"
                CommunityNativeRoomCard(room,communityClock,communityWall,canWatch) {
                    leaveVideoSurface()
                    if (canWatch) openCommunityViewer(rowKey)
                    else { communityRoom=null; showNativeRooms=true }
                }
                return@items
            }
            val (external,post) = displayVideoRows[rowKey] ?: return@items
            @Composable
            fun VideoRow(footer: (@Composable () -> Unit)? = null, nativeLike: (() -> Unit)? = null) {
                val video = external ?: return
                fun handoffQueue() = playbackRows.dropWhile { it.url != video.url }.drop(1)
                    .filter { !it.isLive && !it.isShort && (!it.isMusic || MobsterPlaybackRouter.youtubeVideoId(it.url) != null) }
                    .take(20).map { PlayerQueueItem(url = it.url, title = it.title, thumbnail = it.thumbnail,
                        uploader = it.uploader, platform = it.platform, channelId = it.channelId, channelUrl = it.channelUrl) }
                FeedVideoCard(
                    video = video,
                    isPlaying = !VideoPresentation.active && activePlayer?.url == video.url,
                    isFullscreen = false,
                    onFullscreenChange = { enterFullscreen, positionMs ->
                        run {
                            // Release the card surface while preserving its native service
                            // session.
                            activePlayer = null
                            launchMobsterAudioOrActivity(context, Intent(VideoRequest.ACTION).apply {
                                putExtra(VideoRequest.EXTRA_START_POSITION_MS, positionMs)
                                putExtra(VideoRequest.EXTRA_ATTACH_ACTIVE_VIDEO, true)
                                putExtra(VideoRequest.EXTRA_PLAYER_URL, video.url)
                                putExtra(VideoRequest.EXTRA_PLAYER_TITLE, video.title)
                                putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, video.thumbnail)
                                putExtra(VideoRequest.EXTRA_PLAYER_UPLOADER, video.uploader)
                                putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, video.platform)
                                putExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_ID, video.channelId)
                                putExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_URL, video.channelUrl)
                                putExtra(VideoRequest.EXTRA_PLAYER_SURFACE, if (video.isLive) "live" else "home")
                                if (video.isLive) {
                                    val provider = video.platform.trim().lowercase()
                                    val providerId = mobsterPulseProviderStreamId(provider, video.id, video.url)
                                    val streamId = providerId?.let { mobsterPulseStreamId(provider, it) }
                                    if (!streamId.isNullOrBlank()) {
                                        putExtra(VideoRequest.EXTRA_MOBSTER_LIVE_STREAM_ID, streamId)
                                        putExtra(VideoRequest.EXTRA_MOBSTER_LIVE_PROVIDER, provider)
                                        putExtra(VideoRequest.EXTRA_MOBSTER_LIVE_PROVIDER_STREAM_ID, providerId)
                                    }
                                }
                                putExtra(
                                    VideoRequest.EXTRA_PLAYER_QUEUE_JSON,
                                    encodePlayerQueue(handoffQueue())
                                )
                                putExtra(VideoRequest.EXTRA_START_FULLSCREEN, enterFullscreen)
                            })
                        }
                    },
                    onClosePlayer = {
                        if (!VideoPresentation.active) MobsterPlaybackService.stopForSurfaceChange()
                        manuallyClosedVideo = activePlayer?.url.orEmpty()
                        activePlayer = null
                    },
                    onLike = nativeLike ?: {
                        val selected = FeedEngagement.toggleReaction(context, "like", video.url, video.title,
                            video.uploader, video.platform, feedQuery, surface = "home",
                            duration = video.duration.toLong(), position = playbackRows.indexOf(video),
                            thumbnail = video.thumbnail)
                        Toast.makeText(context, if (selected) "Added to your likes" else "Like removed", Toast.LENGTH_SHORT).show()
                    },
                    onDislike = {
                        val selected = FeedEngagement.toggleReaction(context, "dislike", video.url, video.title,
                            video.uploader, video.platform, feedQuery, surface = "home",
                            duration = video.duration.toLong(), position = playbackRows.indexOf(video),
                            thumbnail = video.thumbnail)
                        Toast.makeText(context, if (selected) "Feedback saved · showing less like this" else "Dislike removed", Toast.LENGTH_SHORT).show()
                    },
                    onSave = {
                        val saved = FeedEngagement.toggleSaved(context, video.url, video.title,
                            video.uploader, video.platform, feedQuery, surface = "home",
                            duration = video.duration.toLong(), position = playbackRows.indexOf(video),
                            thumbnail = video.thumbnail)
                        Toast.makeText(context, if (saved) "Saved to your collection" else "Removed from saved videos", Toast.LENGTH_SHORT).show()
                    },
                    onPlay = play@{
                        if (liveSurface && video.isLive) {
                            leaveVideoSurface()
                            openCommunityViewer(rowKey)
                            return@play
                        }
                        // Explicit user play overrides a previous "Open original" suppression.
                        suppressedAutoPlayUrl = ""
                        manuallyClosedVideo = ""
                        if (video.isMusic && MobsterPlaybackRouter.youtubeVideoId(video.url) == null) {
                            // Hand audio-only sources to the dedicated audio UI. It owns
                            // the same playback service, so the Home card must release
                            // its inline ownership before the Activity starts.
                            if (activePlayer != null) {
                                MobsterPlaybackService.stopForSurfaceChange()
                                activePlayer = null
                            }
                            launchMobsterAudioOrActivity(context, Intent(context, MobsterAudioPlayerActivity::class.java).apply {
                                putExtra(VideoRequest.EXTRA_PLAYER_URL, video.url)
                                putExtra(VideoRequest.EXTRA_PLAYER_TITLE, video.title)
                                putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, video.thumbnail)
                                putExtra(VideoRequest.EXTRA_PLAYER_UPLOADER, video.uploader)
                                putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, video.platform)
                                putExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON,
                                    encodePlayerQueue(playbackRows.dropWhile { it.url != video.url }.drop(1)
                                        .filter { it.isMusic && !it.isLive && !it.isShort }.take(20)
                                        .map { PlayerQueueItem(url = it.url, title = it.title,
                                            thumbnail = it.thumbnail, uploader = it.uploader, platform = it.platform) }))
                            })
                        } else if (video.isShort && !video.isLive) {
                            // Reuse the dedicated Shorts feed under the same account and
                            // provider permissions, with a bounded local selection window.
                            activePlayer = null
                            val eligible = playbackRows.filter { it.isShort && !it.isLive && !it.isMusic &&
                                (it.url.startsWith("https://") || it.url.startsWith("http://")) }
                            val ordered = (eligible + video).distinctBy { it.url }
                            val selected = ordered.indexOfFirst { it.url == video.url }.coerceAtLeast(0)
                            val windowStart = (selected - 10).coerceAtLeast(0)
                            val window = ordered.drop(windowStart).take(32)
                            val session = org.json.JSONArray().apply {
                                window.forEach { item ->
                                    put(JSONObject().put("url", item.url).put("title", item.title)
                                        .put("thumbnail", item.thumbnail).put("uploader", item.uploader)
                                        .put("platform", item.platform).put("duration", item.duration)
                                        .put("width", item.width).put("height", item.height)
                                        .put("channel_follower_count", item.creatorFollowers)
                                        .put("channel_id", item.channelId).put("channel_url", item.channelUrl)
                                        .put("creator_avatar", item.creatorAvatar).put("like_count", item.likeCount))
                                }
                            }
                            launchShortsSession(context, session, selected - windowStart)
                        } else {
                            // A deliberate tap opens the watch page, rather than starting a
                            // second inline preview. Service selection owns source replacement.
                            activePlayer = null
                            launchMobsterAudioOrActivity(context, Intent(VideoRequest.ACTION).apply {
                                putExtra(VideoRequest.EXTRA_PLAYER_URL, video.url)
                                putExtra(VideoRequest.EXTRA_PLAYER_TITLE, video.title)
                                putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, video.thumbnail)
                                putExtra(VideoRequest.EXTRA_PLAYER_UPLOADER, video.uploader)
                                putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, video.platform)
                                putExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_ID, video.channelId)
                                putExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_URL, video.channelUrl)
                                putExtra(VideoRequest.EXTRA_PLAYER_SURFACE, if (video.isLive) "live" else "home")
                                if (video.isLive) {
                                    val provider = video.platform.trim().lowercase()
                                    val providerId = mobsterPulseProviderStreamId(provider, video.id, video.url)
                                    val streamId = providerId?.let { mobsterPulseStreamId(provider, it) }
                                    if (!streamId.isNullOrBlank()) {
                                        putExtra(VideoRequest.EXTRA_MOBSTER_LIVE_STREAM_ID, streamId)
                                        putExtra(VideoRequest.EXTRA_MOBSTER_LIVE_PROVIDER, provider)
                                        putExtra(VideoRequest.EXTRA_MOBSTER_LIVE_PROVIDER_STREAM_ID, providerId)
                                    }
                                }
                                putExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON, encodePlayerQueue(handoffQueue()))
                            })
                        }
                    },
                    onDownload = { downloadTarget = video },
                    onOpen = {
                        // Transfer playback ownership to Browser: stop the Home service
                        // before launching the original source and suppress this card's
                        // automatic restart when the user returns to the feed.
                        suppressedAutoPlayUrl = video.url
                        leaveVideoSurface()
                        context.startActivity(Intent(context, BrowserActivity::class.java).apply {
                            putExtra(BrowserActivity.EXTRA_START_URL, video.url)
                        })
                    },
                    onCopy = { copyFeedLink(context, video.url) },
                    nativeFooter = footer
                )
            }
            if (post != null) {
                interestOwner?.let { owner ->
                    NativePostCard(owner, post, videoCard = { footer, like -> VideoRow(footer, like) }) { all ->
                        nativeMedia = nativeMedia.filterNot { it.id == post.id || (all && it.creatorId == post.creatorId) }
                        navigationCache?.clearMemory("native-home")
                    }
                }
            } else Column {
                VideoRow()
                if (!liveSurface && videos.firstOrNull()?.url == external?.url)
                    PrimaryProviderShelf(visibleProviderRows, onOpen = ::openPrimarySource)
            }
        }
        if (videos.isNotEmpty() && loading && !refreshMode) {
            item(key = "append-skeleton") { FeedSkeletonCard() }
        }
        item {
            if (!liveSurface && videos.isEmpty()) PrimaryProviderShelf(visibleProviderRows,onOpen=::openPrimarySource)
            when {
                loading -> Text("Loading more videos…", Modifier.fillMaxWidth().padding(8.dp),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                retryScheduled -> Text("Finding more videos…", Modifier.fillMaxWidth().padding(8.dp),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                videos.isNotEmpty() && !hasMore && (message.startsWith("No new videos") || message.startsWith("Couldn't connect")) -> {
                    TextButton(onClick = { refreshHomeFeed() }) { Text("Retry discovery") }
                }
                hasMore && videos.isNotEmpty() -> {
                    // Normal pagination has no button. Only an actual failure offers retry.
                    if (message.startsWith("Couldn't load")) TextButton(onClick = {
                        scope.launch { load(feedQuery, page + 1, append = true) }
                    }) { Text("Retry") }
                }
                displayKeys.isNotEmpty() || (!liveSurface && playlists.isNotEmpty()) -> Text("You're all caught up.", Modifier.fillMaxWidth().padding(8.dp),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                !loading -> Surface(
                    onClick = {
                        page = 0
                        hasMore = true
                        scope.launch { load(feedQuery, 0, false) }
                    },
                    modifier = Modifier.fillMaxWidth().heightIn(min = MobsterTouchTarget.minimum),
                    shape = RoundedCornerShape(MobsterCorners.card),
                    color = MaterialTheme.colorScheme.surfaceVariant
                ) {
                    Column(Modifier.padding(MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                        Text("No videos loaded", style = MaterialTheme.typography.titleMedium)
                        Text(
                            message.ifBlank { "Discovery returned no videos. Check your connection and retry." },
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        Text("Retry discovery", style = MaterialTheme.typography.labelLarge,
                            color = MaterialTheme.colorScheme.primary)
                    }
                }
            }
        }
    }
    }
    androidx.compose.material.pullrefresh.PullRefreshIndicator(
        refreshing = refreshing,
        state = pullRefreshState,
        modifier = Modifier.align(Alignment.TopCenter)
    )
    }
    downloadTarget?.let { video ->
        val cookie = runCatching { CookieManager.getInstance().getCookie(video.url).orEmpty() }.getOrDefault("")
        val headers = JSONObject().apply {
            put("referer", video.url)
            put("user-agent", runCatching { android.webkit.WebSettings.getDefaultUserAgent(context) }.getOrDefault(""))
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

private fun formatFeedCount(value: Long): String = when {
    value >= 1_000_000_000L -> String.format(java.util.Locale.US, "%.1fB", value / 1_000_000_000.0)
    value >= 1_000_000L -> String.format(java.util.Locale.US, "%.1fM", value / 1_000_000.0)
    value >= 1_000L -> String.format(java.util.Locale.US, "%.1fK", value / 1_000.0)
    else -> value.toString()
}

private fun fetchWebSuggestions(query: String): List<String> {
    val connection = (URL("https://suggestqueries.google.com/complete/search?client=firefox&q=" +
        Uri.encode(query)).openConnection() as HttpURLConnection).apply {
        connectTimeout = 2500
        readTimeout = 2500
        requestMethod = "GET"
        setRequestProperty("User-Agent", "Mobster/1.0")
    }
    return try {
        val body = connection.inputStream.bufferedReader().use { it.readText() }
        val root = org.json.JSONArray(body)
        val values = root.optJSONArray(1) ?: return emptyList()
        buildList {
            for (i in 0 until values.length()) {
                val value = values.optString(i).trim()
                if (value.isNotBlank()) add(value)
            }
        }.distinct().take(6)
    } catch (_: Exception) {
        emptyList()
    } finally {
        connection.disconnect()
    }
}

private suspend fun regionalDiscoveryLabel(context: Context): String =
    withContext(Dispatchers.IO) {
        val country = java.util.Locale.getDefault()
            .getDisplayCountry(java.util.Locale.ENGLISH).ifBlank { "India" }
        val granted = androidx.core.content.ContextCompat.checkSelfPermission(
            context, android.Manifest.permission.ACCESS_COARSE_LOCATION
        ) == android.content.pm.PackageManager.PERMISSION_GRANTED
        if (!granted) return@withContext country

        val manager = context.getSystemService(Context.LOCATION_SERVICE) as? android.location.LocationManager
            ?: return@withContext country
        val location = listOf(
            android.location.LocationManager.NETWORK_PROVIDER,
            android.location.LocationManager.PASSIVE_PROVIDER
        ).mapNotNull { provider ->
            runCatching { manager.getLastKnownLocation(provider) }.getOrNull()
        }.maxByOrNull { it.time }?.takeIf {
            it.time > 0L && System.currentTimeMillis() - it.time <= 7L * 24L * 60L * 60L * 1_000L
        } ?: return@withContext country

        val address = runCatching {
            @Suppress("DEPRECATION")
            android.location.Geocoder(context, java.util.Locale.getDefault())
                .getFromLocation(location.latitude, location.longitude, 1)
                ?.firstOrNull()
        }.getOrNull()
        val locality = address?.locality ?: address?.subAdminArea ?: address?.adminArea
        listOf(locality, address?.adminArea, country)
            .filterNotNull().map { it.trim() }.filter { it.isNotBlank() }.distinct()
            .joinToString(" ").ifBlank { country }
    }

private fun findMobsterActivity(context: Context): android.app.Activity? {
    var current: android.content.Context = context
    while (true) {
        if (current is android.app.Activity) return current
        val wrapper = current as? android.content.ContextWrapper ?: return null
        current = wrapper.baseContext
    }
}

private fun NativePost.asFeedVideo() = FeedVideo(id, title, reference, "", creator, duration, "Mobster",
    channelId = creatorId, viewCount = row.optLong("viewCount"), likeCount = row.optLong("likeCount"),
    nativeShort = row.optBoolean("isShort"))

@Composable
internal fun NativeFeedVideo(post: NativePost, play: () -> Unit, like: () -> Unit, footer: @Composable () -> Unit) {
    val video = post.asFeedVideo()
    FeedVideoCard(video, false, false, { _, _ -> play() }, {}, play, like, {}, {}, {}, play, {}, footer)
}

@Composable
private fun FeedVideoCard(
    video: FeedVideo,
    isPlaying: Boolean,
    isFullscreen: Boolean,
    onFullscreenChange: (Boolean, Long) -> Unit,
    onClosePlayer: () -> Unit,
    onPlay: () -> Unit,
    onLike: () -> Unit,
    onDislike: () -> Unit,
    onSave: () -> Unit,
    onDownload: () -> Unit,
    onOpen: () -> Unit,
    onCopy: () -> Unit,
    nativeFooter: (@Composable () -> Unit)? = null
) {
    val context = LocalContext.current
    val accountToken by YouTubeAccountSession.accessToken.collectAsState()
    val accountProfileRevision by YouTubeAccountSession.profileRevision.collectAsState()
    val actionScope = rememberCoroutineScope()
    val subscriptionOwner by MobsterSession.accountId.collectAsState()
    val subscriptions by MobsterExternalSubscriptions.state.collectAsState()
    val subscriptionKey = MobsterExternalSubscriptions.key(video.platform,video.channelId,video.channelUrl)
    var creatorActionBusy by remember(subscriptionOwner,subscriptionKey) { mutableStateOf(false) }
    val creatorFollowed = subscriptions.owner==subscriptionOwner && subscriptions.entries.any { it.key==subscriptionKey }
    var liked by remember(video.url, subscriptionOwner) {
        mutableStateOf(FeedEngagement.isLiked(context, video.url))
    }
    var disliked by remember(video.url, subscriptionOwner) { mutableStateOf(FeedEngagement.isDisliked(context, video.url)) }
    var saved by remember(video.url, subscriptionOwner) { mutableStateOf(FeedEngagement.isSaved(context, video.url)) }
    val cloudLiked by MobsterCloudInteractions.likedFlow.collectAsState()
    val cloudDisliked by MobsterCloudInteractions.dislikedFlow.collectAsState()
    val cloudSaved by MobsterCloudInteractions.savedFlow.collectAsState()
    var moreExpanded by remember(video.url) { mutableStateOf(false) }
    var currentPositionMs by remember(video.url) { mutableStateOf(0L) }
    var discussionShowing by remember(video.url, subscriptionOwner) { mutableStateOf(false) }
    val engagement = rememberVideoEngagementCounts(video.url,
        isPlaying && nativeFooter == null && !video.isLive, discussionShowing)

    val reactionRevision by MobsterNativeLibrary.reactionChanges.collectAsState()
    LaunchedEffect(video.url, subscriptionOwner, reactionRevision, isPlaying) {
        val owner = subscriptionOwner ?: return@LaunchedEffect
        if (!isPlaying || nativeFooter != null) return@LaunchedEffect
        try {
            val state = MobsterNativeLibrary.reactionState(owner, video.url)
            if (MobsterSession.accountId.value == owner) {
                liked = state.liked
                disliked = state.disliked
                saved = state.saved
            }
        } catch (cancelled: kotlinx.coroutines.CancellationException) { throw cancelled }
        catch (_: Exception) { /* Keep the last confirmed state. */ }
    }
    LaunchedEffect(accountToken, accountProfileRevision, video.channelId, video.url, subscriptionOwner) {
        if (subscriptionOwner != null) return@LaunchedEffect
        if (video.platform.contains("youtube", true)) {
            if (accountToken != null) {
                liked = FeedEngagement.isLiked(context, video.url) ||
                    YouTubeAccountClient.isVideoLiked(context, video.url)
            } else if (!YouTubeAccountClient.isAccountConnected(context)) {
                liked = FeedEngagement.isLiked(context, video.url)
            }
        }
    }

    LaunchedEffect(cloudLiked, cloudDisliked, cloudSaved, accountToken, video.url, subscriptionOwner) {
        if (subscriptionOwner != null) return@LaunchedEffect
        val cloudLikeSelected = cloudLiked.any { it.url == video.url }
        liked = if (video.platform.contains("youtube", true) && accountToken != null) {
            cloudLikeSelected || YouTubeAccountClient.isVideoLiked(context, video.url)
        } else cloudLikeSelected
        disliked = cloudDisliked.any { it.url == video.url }
        saved = cloudSaved.any { it.url == video.url }
    }

    fun setLiked(next: Boolean) {
        if (liked == next) return
        liked = next
        if (next) disliked = false
        onLike()
        if (video.platform.contains("youtube", true)) {
            val token = accountToken
            if (token != null) {
                val rating = if (next) "like" else "none"
                actionScope.launch {
                    runCatching { YouTubeAccountClient.rateVideo(token, video.url, rating) }
                        .onSuccess {
                            YouTubeAccountClient.updateLikedVideoCache(context, video.url, rating == "like")
                        }
                        .onFailure {
                            Toast.makeText(context, it.localizedMessage ?: "YouTube like action failed.", Toast.LENGTH_LONG).show()
                        }
                }
            } else if (next) {
                Toast.makeText(context, "This like is saved in Mobster. Connect YouTube in Me to like on YouTube too.", Toast.LENGTH_LONG).show()
            }
        }
    }

    fun toggleCreatorSubscription() {
        val owner = subscriptionOwner
        val key = subscriptionKey
        if (owner==null) {
            Toast.makeText(context,"Sign in to Mobster to follow creators.",Toast.LENGTH_SHORT).show()
            return
        }
        if (key==null || creatorActionBusy) return
        actionScope.launch {
            creatorActionBusy=true
            try {
                MobsterExternalSubscriptions.change(owner,key,video.uploader,!creatorFollowed)
            } catch (cancelled:kotlinx.coroutines.CancellationException) { throw cancelled }
            catch (_:Exception) { Toast.makeText(context,"Could not update subscription.",Toast.LENGTH_SHORT).show() }
            finally { creatorActionBusy=false }
        }
    }

    fun toggleDislike() {
        disliked = !disliked
        if (disliked) liked = false
        onDislike()
    }

    fun toggleSaved() {
        saved = !saved
        onSave()
    }

    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .clipToBounds(),
        shape = RoundedCornerShape(topStart = 0.dp, topEnd = 0.dp, bottomStart = MobsterCorners.card, bottomEnd = MobsterCorners.card),
        color = MaterialTheme.colorScheme.background
    ) {
        Column(Modifier.fillMaxWidth()) {
            if (isPlaying) {
                val headers = JSONObject().apply {
                    put("referer", video.url)
                    put("user-agent", runCatching { android.webkit.WebSettings.getDefaultUserAgent(context) }.getOrDefault(""))
                }.toString()
                val playbackStarted = {
                    WatchHistoryStore.record(context, WatchHistoryEntry(
                        url = video.url, title = video.title, thumbnail = video.thumbnail,
                        uploader = video.uploader, platform = video.platform
                    ))
                }
                val pulseProvider = when (video.platform.trim().lowercase()) {
                    "youtube", "youtube.com", "youtu.be" -> "youtube"
                    else -> video.platform.trim().lowercase()
                }
                val pulseProviderStreamId = mobsterPulseProviderStreamId(pulseProvider, video.id, video.url)
                val pulseStreamId = if (video.isLive) {
                    pulseProviderStreamId?.let { mobsterPulseStreamId(pulseProvider, it) }
                } else null

                // Home owns a stable landscape media viewport; player fits the actual
                // stream within it. Fullscreen remains source-aware.
                val feedAspectRatio = 16f / 9f
                Box(Modifier.fillMaxWidth()
                    .aspectRatio(feedAspectRatio).clipToBounds()) {
                    ResolvedMediaPlayer(
                        pageUrl = video.url,
                        mediaTitle = video.title,
                        requestHeadersJson = headers,
                        modifier = Modifier.fillMaxSize(),
                        thumbnailUrl = video.thumbnail,
                        autoplayMuted = false,
                        attachActiveVideo = true,
                        uploader = video.uploader,
                        platform = video.platform,
                        recommendationSurface = if (video.isLive) "live" else "home",
                        showPlayerMenu = false,
                        isFullscreen = isFullscreen,
                        onToggleFullscreen = { onFullscreenChange(!isFullscreen, currentPositionMs) },
                        onDownload = onDownload,
                        onPlaybackStarted = playbackStarted,
                        onProgress = { position, _ -> currentPositionMs = position },
                        onClosePlayer = onClosePlayer
                    )
                    if (!pulseStreamId.isNullOrBlank()) {
                        MobsterPulseOverlay(
                            streamId = pulseStreamId,
                            provider = pulseProvider,
                            providerStreamId = pulseProviderStreamId.orEmpty(),
                            modifier = Modifier.fillMaxSize()
                        )
                    }
                    // Shared native chrome owns the only inline playback overlay.
                }
            } else {
                Box(Modifier.fillMaxWidth().aspectRatio(16f / 9f)) {
                    Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.surfaceVariant)
                        .pointerInput(video.url, liked) {
                            detectTapGestures(onTap = { onPlay() },
                                onDoubleTap = { if (nativeFooter != null) onLike() else if (!video.isLive) setLiked(true) })
                        }, contentAlignment = Alignment.Center) {
                        MobsterVideoPoster(video.url, video.thumbnail, contentDescription = video.title,
                            modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Fit) {
                            IconButton(onClick = onPlay, modifier = Modifier.size(48.dp)) {
                                Icon(Icons.Outlined.PlayArrow, "Play video", Modifier.size(32.dp),
                                    tint = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                    }
                    val streamBadge = when {
                        video.isLive -> "LIVE"
                        video.liveStatus == "is_upcoming" -> "UPCOMING"
                        video.liveStatus == "was_live" -> "ENDED"
                        video.isShort -> "SHORT"
                        else -> ""
                    }
                    if (streamBadge.isNotBlank()) {
                        Surface(
                            modifier = Modifier.align(Alignment.TopStart).padding(10.dp),
                            shape = RoundedCornerShape(6.dp),
                            color = if (video.isLive) MobsterPalette.BrandRed else Color.Black.copy(alpha = 0.78f)
                        ) {
                            Text(
                                streamBadge,
                                Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                                color = Color.White,
                                style = MaterialTheme.typography.labelSmall,
                                fontWeight = FontWeight.Bold
                            )
                        }
                    }
                    if (video.duration > 0) {
                        Surface(
                            modifier = Modifier.align(Alignment.BottomEnd).padding(10.dp),
                            shape = RoundedCornerShape(6.dp),
                            color = Color.Black.copy(alpha = 0.78f)
                        ) {
                            Text(
                                "${video.duration / 60}:${(video.duration % 60).toString().padStart(2, '0')}",
                                Modifier.padding(horizontal = 7.dp, vertical = 4.dp),
                                color = Color.White,
                                style = MaterialTheme.typography.labelSmall
                            )
                        }
                    }
                }
            }
            if (nativeFooter != null) nativeFooter() else Column(Modifier.fillMaxWidth()
                .mobsterAmbientThumbnail(video.thumbnail)
                .padding(start = 16.dp, end = 8.dp, top = 12.dp, bottom = 6.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    if (video.creatorAvatar.isNotBlank()) {
                        AsyncImage(model = video.creatorAvatar, contentDescription = null,
                            modifier = Modifier.size(36.dp).clip(CircleShape), contentScale = ContentScale.Crop)
                    } else {
                        Surface(modifier = Modifier.size(36.dp), shape = CircleShape,
                            color = MaterialTheme.colorScheme.surfaceVariant) {
                            Box(contentAlignment = Alignment.Center) {
                                Text(video.uploader.firstOrNull()?.uppercase() ?: "•")
                            }
                        }
                    }
                    Column(Modifier.weight(1f)) {
                        Text(video.title, style = MaterialTheme.typography.titleLarge.copy(fontSize = 20.sp),
                            fontWeight = FontWeight.Medium, maxLines = 2, overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.clickable { if (isPlaying) onFullscreenChange(false, currentPositionMs) else onPlay() })
                        val metadata = buildList {
                            add(video.uploader.ifBlank { video.platform })
                            if (video.viewCount > 0) add(formatFeedCount(video.viewCount) + " views")
                            if (video.platform.isNotBlank() && !video.platform.equals(video.uploader, true)) add(video.platform)
                        }.filter { it.isNotBlank() }.distinct().joinToString(" · ")
                        if (metadata.isNotBlank()) Text(metadata, style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1,
                            overflow = TextOverflow.Ellipsis)
                    }
                    FeedVideoOverflowMenu(
                        expanded = moreExpanded, onExpandedChange = { moreExpanded = it }, video = video,
                        liked = liked, disliked = disliked, saved = saved, creatorFollowed = creatorFollowed,
                        creatorActionBusy = creatorActionBusy, onToggleCreatorFollow = ::toggleCreatorSubscription,
                        onToggleLike = { setLiked(!liked) }, onToggleDislike = ::toggleDislike,
                        onToggleSave = ::toggleSaved, onDownload = onDownload, onShare = { shareFeedVideo(context, video) },
                        onOpen = onOpen, onCopy = onCopy, iconTint = MaterialTheme.colorScheme.onSurface
                    )
                }
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween) {
                    if (!video.isLive) {
                        MobsterFeedAction(if (liked) Icons.Filled.ThumbUp else Icons.Outlined.ThumbUp,
                            if (liked) "Unlike" else "Like", { setLiked(!liked) },
                            label = engagement?.likes?.let { formatFeedCount(it) + " Mobster" }, selected = liked)
                        MobsterDiscussionAction(video.url, tint = MaterialTheme.colorScheme.onSurface,
                            knownCount = engagement?.comments, onOpenChanged = { discussionShowing = it })
                    }
                    MobsterFeedAction(Icons.Outlined.Share, "Share", { shareFeedVideo(context, video) }, label = "Share")
                    MobsterFeedAction(if (saved) Icons.Filled.Bookmark else Icons.Outlined.BookmarkBorder,
                        if (saved) "Remove from saved" else "Save", ::toggleSaved, selected = saved)

                }
            }
        }
    }
}

@Composable
private fun FeedVideoOverflowMenu(
    expanded: Boolean,
    onExpandedChange: (Boolean) -> Unit,
    video: FeedVideo,
    liked: Boolean,
    disliked: Boolean,
    saved: Boolean,
    creatorFollowed: Boolean,
    creatorActionBusy: Boolean,
    onToggleCreatorFollow: () -> Unit,
    onToggleLike: () -> Unit,
    onToggleDislike: () -> Unit,
    onToggleSave: () -> Unit,
    onDownload: () -> Unit,
    onShare: () -> Unit,
    onOpen: () -> Unit,
    onCopy: () -> Unit,
    modifier: Modifier = Modifier,
    iconTint: Color = Color.White
) {
    val context = LocalContext.current
    fun openMetadataUrl(url: String) {
        if (!url.startsWith("https://") && !url.startsWith("http://")) return
        runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
    }
    var detailsExpanded by remember(video.url) { mutableStateOf(false) }
    Box(modifier) {
        IconButton(
            onClick = { onExpandedChange(true) },
            modifier = Modifier.size(MobsterTouchTarget.minimum)
        ) {
            Icon(Icons.Outlined.MoreHoriz, contentDescription = "More video actions", modifier = Modifier.size(21.dp), tint = iconTint)
        }
        DropdownMenu(expanded = expanded, onDismissRequest = { onExpandedChange(false) }) {
            if (!video.isLive) {
                DropdownMenuItem(
                    text = { Text(if (disliked) "Remove dislike" else "Not for me") },
                    leadingIcon = { Icon(Icons.Outlined.ThumbDown, contentDescription = null) },
                    onClick = { onExpandedChange(false); onToggleDislike() }
                )
            }
            if (MobsterExternalSubscriptions.key(video.platform,video.channelId,video.channelUrl)!=null) {
                DropdownMenuItem(enabled=!creatorActionBusy,
                    text={Text(if(creatorFollowed) "Unfollow" else if(video.platform.contains("youtube",true)) "Subscribe" else "Follow")},
                    onClick={onExpandedChange(false); onToggleCreatorFollow()})
            }
            DropdownMenuItem(
                text = { Text(if (saved) "Remove from saved" else "Save") },
                leadingIcon = { Icon(Icons.Outlined.BookmarkBorder, contentDescription = null) },
                onClick = { onExpandedChange(false); onToggleSave() }
            )
            DropdownMenuItem(
                text = { Text("Share") },
                leadingIcon = { Icon(Icons.Outlined.Share, contentDescription = null) },
                onClick = { onExpandedChange(false); onShare() }
            )
            DropdownMenuItem(
                text = { Text("Download") },
                leadingIcon = { Icon(Icons.Outlined.Download, null) },
                onClick = { onExpandedChange(false); onDownload() }
            )
            DropdownMenuItem(
                text = { Text("Open original") },
                leadingIcon = { Icon(Icons.Outlined.OpenInNew, null) },
                onClick = { onExpandedChange(false); onOpen() }
            )
            DropdownMenuItem(
                text = { Text("Video details") },
                onClick = { onExpandedChange(false); detailsExpanded = true }
            )
        }
        if (detailsExpanded) {
            AlertDialog(
                onDismissRequest = { detailsExpanded = false },
                title = { Text("Video details") },
                text = {
                    Column(verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                        Text(video.title, style = MaterialTheme.typography.titleMedium)
                        if (video.uploader.isNotBlank()) Text("Creator · ${video.uploader}")
                        Text("Platform · ${video.platform}")
                        if (video.sourceUrl.isNotBlank()) TextButton(onClick = { openMetadataUrl(video.sourceUrl) }) {
                            Text("Open source")
                        }
                        if (video.license.isNotBlank()) {
                            Text("License · ${video.license}")
                            if (video.licenseUrl.isNotBlank()) TextButton(onClick = { openMetadataUrl(video.licenseUrl) }) {
                                Text("Open license")
                            }
                        }
                    }
                },
                confirmButton = {
                    TextButton(onClick = { detailsExpanded = false }) { Text("Close") }
                },
            )
        }
    }
}

private fun homeFeedCategories(): List<String> = listOf(
    "Music", "Comedy", "Technology", "Sports", "Movies", "Travel", "Cooking recipes", "Gaming"
)

private fun shareFeedVideo(context: Context, video: FeedVideo) {
    FeedEngagement.record(context, "share_intent", video.url, video.title,
        video.uploader, video.platform, surface = "home", duration = video.duration.toLong())
    val send = Intent(Intent.ACTION_SEND).apply {
        type = "text/plain"
        putExtra(Intent.EXTRA_TEXT, video.url)
    }
    runCatching { context.startActivity(Intent.createChooser(send, "Share video")) }
        .onFailure { Toast.makeText(context, "Unable to share this video.", Toast.LENGTH_SHORT).show() }
}

private fun copyFeedLink(context: Context, url: String) {
    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    clipboard.setPrimaryClip(ClipData.newPlainText("Video link", url))
    Toast.makeText(context, "Video link copied", Toast.LENGTH_SHORT).show()
}


@Composable
private fun FeedSkeletonCard() {
    val shape = RoundedCornerShape(MobsterCorners.card)
    Card(
        modifier = Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md),
        shape = shape,
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
    ) {
        Column(
            Modifier.fillMaxWidth().padding(MobsterSpacing.sm),
            verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)
        ) {
            // Fixed geometry: no shimmer, translation, or animated placement that
            // can make the feed body appear to move while the user scrolls.
            Box(
                Modifier.fillMaxWidth().aspectRatio(16f / 9f)
                    .clip(RoundedCornerShape(13.dp))
                    .background(MaterialTheme.colorScheme.surfaceVariant)
            )
            Box(
                Modifier.fillMaxWidth(0.78f).height(12.dp).clip(RoundedCornerShape(8.dp))
                    .background(MaterialTheme.colorScheme.surfaceVariant)
            )
            Box(
                Modifier.fillMaxWidth(0.46f).height(10.dp).clip(RoundedCornerShape(8.dp))
                    .background(MaterialTheme.colorScheme.surfaceVariant)
            )
        }
    }
}
