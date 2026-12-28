package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.PersonOutline
import androidx.compose.material.icons.outlined.QueueMusic
import androidx.compose.material.icons.outlined.MusicNote
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

internal fun isMobsterAudio(item: SavedMediaItem): Boolean =
    item.mimeType?.startsWith("audio/", true) == true ||
        item.name.substringAfterLast('.', "").lowercase() in setOf("mp3", "m4a", "aac", "ogg", "opus", "wav", "flac")

internal fun mobsterLocalAudioIntent(context: Context, item: SavedMediaItem,
                                    queue: List<SavedMediaItem> = emptyList()): Intent =
    Intent(context, MobsterAudioPlayerActivity::class.java)
        .setData(item.uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        .putExtra(VideoRequest.EXTRA_PLAYER_TITLE, item.name.substringBeforeLast('.'))
        .putExtra(MobsterAudioPlayerActivity.EXTRA_LOCAL_QUEUE, JSONArray().apply {
            queue.filter { isMobsterAudio(it) }.take(100).forEach {
                put(JSONObject().put("uri", it.uri.toString()).put("title", it.name.substringBeforeLast('.')))
            }
        }.toString())

internal data class MusicNavigationSnapshot(
    val rows:List<PlayerQueueItem>,val anchor:String?,val offset:Int,
    val cursor:String?=null,val feedback:Map<String,MobsterMusicFeedApi.Feedback> = emptyMap(),
    val verifiedAt:Long=-1,val marker:String?=null,val publicationRevision:Long=-1,
    val feedbackRevision:Long=-1,val remoteRevision:Long=-1
) {
    fun fresh(now:Long,currentMarker:String?,publication:Long,feedbackVersion:Long,remote:Long)=
        rows.isNotEmpty() && verifiedAt>=0 && now-verifiedAt in 0..60_000L &&
            marker!=null && marker==currentMarker && publicationRevision==publication &&
            feedbackRevision==feedbackVersion && remoteRevision==remote
}
internal data class ExternalMusicNavigationSnapshot(val rows:List<PlayerQueueItem>,val page:Int,
    val continuation:String,val more:Boolean,val emptyPages:Int,val verifiedAt:Long) {
    fun fresh(now:Long)=rows.isNotEmpty() && verifiedAt>=0 && now-verifiedAt in 0..60_000L
}

@Composable
internal fun MobsterMusicLibrary(
    onDownloads: () -> Unit,
    navigationTailClearance: androidx.compose.ui.unit.Dp = 0.dp,
    onRootSurfaceChanged: (Boolean) -> Unit = {}
) {
    val context = LocalContext.current
    var tracks by remember { mutableStateOf<List<SavedMediaItem>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    val owner by MobsterSession.accountId.collectAsState()
    LaunchedEffect(owner) {
        val account = owner
        withContext(Dispatchers.IO) {
            MobsterOfflineAudioIndex.backfill(context.applicationContext, account)
        }
    }
    var collection by rememberSaveable(owner) { mutableStateOf("feed") }
    val musicQuery = ""
    val scope = rememberCoroutineScope()
    var openQuery by rememberSaveable(owner) { mutableStateOf("") }
    var openSubmitted by remember(owner) { mutableStateOf("") }
    var openRows by remember(owner) { mutableStateOf<List<MobsterMusicFeedApi.OpenTrack>>(emptyList()) }
    var openNext by remember(owner) { mutableStateOf<MobsterProviderFeedApi.Continuation?>(null) }
    var openBusy by remember(owner) { mutableStateOf(false) }
    var openError by remember(owner) { mutableStateOf(false) }
    var openRestartRequired by remember(owner) { mutableStateOf(false) }
    var openFailedCursor by remember(owner) { mutableStateOf<MobsterProviderFeedApi.Continuation?>(null) }
    var openRetry by remember(owner) { mutableIntStateOf(0) }
    var openNoGrowth by remember(owner) { mutableIntStateOf(0) }
    var openRefresh by remember(owner) { mutableIntStateOf(0) }
    LaunchedEffect(owner, collection, openSubmitted, openRefresh) {
        if (collection != "open" || openSubmitted.length < 2) return@LaunchedEffect
        openRows = emptyList(); openNext = null; openBusy = true; openError = false
        openRestartRequired = false; openFailedCursor = null; openNoGrowth = 0
        try {
            val page = MobsterMusicFeedApi.openMusic(owner, openSubmitted)
            openRows = page.tracks.distinctBy { it.id }; openNext = page.cursor
        } catch (e: CancellationException) { throw e }
        catch (e: AccountError) { openError = true; openRestartRequired = e.status in setOf(400,401) }
        catch (_: Exception) { openError = true }
        finally { openBusy = false }
    }
    fun openSource(url: String) {
        try {
            context.startActivity(Intent(context, BrowserActivity::class.java)
                .putExtra(BrowserActivity.EXTRA_START_URL, url))
        } catch (_: android.content.ActivityNotFoundException) {
            android.widget.Toast.makeText(context, "No browser available", android.widget.Toast.LENGTH_SHORT).show()
        }
    }
    var creatorQuery by rememberSaveable(owner) { mutableStateOf("") }
    var submittedCreatorQuery by remember(owner) { mutableStateOf("") }
    var creatorRows by remember(owner) { mutableStateOf<List<MobsterMusicFeedApi.Creator>>(emptyList()) }
    var creatorCursor by remember(owner) { mutableStateOf<String?>(null) }
    var creatorBusy by remember(owner) { mutableStateOf(false) }
    var creatorError by remember(owner) { mutableStateOf(false) }
    var creatorRefresh by remember(owner) { mutableIntStateOf(0) }
    var creatorTitle by remember(owner) { mutableStateOf("") }
    val creatorNavigation by MobsterMusicNavigation.creator.collectAsState()
    LaunchedEffect(owner, creatorNavigation) {
        val incoming = creatorNavigation ?: return@LaunchedEffect
        val selected = MobsterMusicNavigation.take(incoming, owner) ?: return@LaunchedEffect
        creatorTitle = selected.title
        collection = "creator:" + selected.id
    }

    LaunchedEffect(owner, collection, submittedCreatorQuery, creatorRefresh) {
        if (collection != "creators") return@LaunchedEffect
        creatorBusy = true; creatorError = false; creatorCursor = null; creatorRows = emptyList()
        try {
            val page = MobsterMusicFeedApi.creators(owner, submittedCreatorQuery)
            creatorRows = page.creators; creatorCursor = page.cursor
        } catch (e: CancellationException) { throw e }
        catch (_: Exception) { creatorError = true }
        finally { creatorBusy = false }
    }
    var playlists by remember(owner) { mutableStateOf<List<MobsterMusicFeedApi.Playlist>>(emptyList()) }
    var playlistBusy by remember(owner) { mutableStateOf(false) }
    var playlistError by remember(owner) { mutableStateOf(false) }
    var playlistRefresh by remember(owner) { mutableIntStateOf(0) }
    var addTrack by remember(owner) { mutableStateOf<PlayerQueueItem?>(null) }
    var naming by remember(owner) { mutableStateOf(false) }
    var editPlaylist by remember(owner) { mutableStateOf<MobsterMusicFeedApi.Playlist?>(null) }
    var deletePlaylist by remember(owner) { mutableStateOf<MobsterMusicFeedApi.Playlist?>(null) }
    var playlistName by remember(owner) { mutableStateOf("") }
    val activePlaylist = playlists.firstOrNull { collection == "playlist:" + it.id }
    LaunchedEffect(owner, playlistRefresh, collection == "playlists", addTrack != null) {
        val account = owner ?: return@LaunchedEffect
        if (collection != "playlists" && !collection.startsWith("playlist:") && addTrack == null) return@LaunchedEffect
        playlistBusy = true; playlistError = false
        try { playlists = MobsterMusicFeedApi.playlists(account) }
        catch (e: CancellationException) { throw e }
        catch (_: Exception) { playlistError = true }
        finally { playlistBusy = false }
    }
    val navigationCache = LocalMobsterFeedNavigation.current
    val sessionGeneration by MobsterSession.sessionGeneration.collectAsState()
    val publicationRevision by MobsterHomePublication.revision.collectAsState()
    val directMusicFeedbackRevision by MobsterMusicFeedApi.feedbackRevision.collectAsState()
    val nativeReactionRevision by MobsterNativeLibrary.reactionChanges.collectAsState()
    val musicFeedbackRevision=directMusicFeedbackRevision+nativeReactionRevision
    val remoteMusicRevision=MobsterRealtimeRevision(owner,"content","relationships")
    val navigationSnapshot = remember(navigationCache, owner, collection,sessionGeneration) {
        if (collection == "feed") {
            navigationCache?.read("music", MusicNavigationSnapshot::class.java)
                ?: navigationCache?.disk?.read("music")?.let { saved ->
                    MusicNavigationSnapshot(saved.rows.map {
                        PlayerQueueItem(url = it.key, title = it.title, artist = it.creator, platform = "Mobster")
                    }, saved.anchor, saved.offset)
                }
        } else null
    }
    fun snapshotFresh()=navigationSnapshot?.fresh(android.os.SystemClock.elapsedRealtime(),
        MobsterMusicFeedApi.sessionMarker(owner),publicationRevision,musicFeedbackRevision,remoteMusicRevision)==true
    val warmFresh=snapshotFresh()
    var cachedPreview by remember(owner,collection,sessionGeneration) { mutableStateOf(navigationSnapshot!=null && !warmFresh) }
    var recommendations by remember(owner,collection,sessionGeneration) { mutableStateOf(navigationSnapshot?.rows.orEmpty()) }
    var nextCursor by remember(owner,collection,sessionGeneration) { mutableStateOf(navigationSnapshot?.cursor.takeIf { warmFresh }) }
    var feedBusy by remember(owner,collection,sessionGeneration) { mutableStateOf(!warmFresh) }
    var verifiedAt by remember(owner,collection,sessionGeneration) { mutableLongStateOf(navigationSnapshot?.verifiedAt ?: -1) }
    var verifiedMarker by remember(owner,collection,sessionGeneration) { mutableStateOf(navigationSnapshot?.marker) }
    var verifiedPublication by remember(owner,collection,sessionGeneration) { mutableLongStateOf(navigationSnapshot?.publicationRevision ?: -1) }
    var verifiedFeedback by remember(owner,collection,sessionGeneration) { mutableLongStateOf(navigationSnapshot?.feedbackRevision ?: -1) }
    var verifiedRemote by remember(owner,collection,sessionGeneration) { mutableLongStateOf(navigationSnapshot?.remoteRevision ?: -1) }
    var feedError by remember(owner, collection) { mutableStateOf(false) }
    var emptyFeedPages by remember(owner, collection) { mutableIntStateOf(0) }
    var feedRefresh by remember(owner) { mutableIntStateOf(0) }
    var feedback by remember(owner,collection,sessionGeneration) {
        mutableStateOf(navigationSnapshot?.feedback.takeIf { warmFresh }.orEmpty())
    }
    var pendingFeedback by remember(owner, collection) { mutableStateOf<Set<String>>(emptySet()) }
    fun updateFeedback(track: PlayerQueueItem, kind: String) {
        val key = track.url
        if (key in pendingFeedback) return
        pendingFeedback = pendingFeedback + key
        val account = owner
        val selected = collection
        scope.launch {
            try {
                val id = MobsterMusicFeedApi.contentId(key)
                val updated = if (account != null && id != null && kind in setOf("like", "unlike")) {
                    val result = MobsterNativeLibrary.setMusicPostReaction(account, id, if (kind == "like") "like" else "none")
                    val previous = feedback[key] ?: MobsterMusicFeedApi.Feedback()
                    mapOf(key to previous.copy(liked = result.getBoolean("liked")))
                } else {
                    MobsterMusicFeedApi.event(key, kind, owner = account)
                    MobsterMusicFeedApi.feedback(account, listOf(key))
                }
                if (MobsterSession.accountId.value != account || collection != selected) return@launch
                feedback = feedback + updated
                if ((selected == "saved" && updated[key]?.saved == false) ||
                    (selected == "liked" && updated[key]?.liked == false)) {
                    recommendations = recommendations.filterNot { it.url == key }
                }
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { android.widget.Toast.makeText(context, "Could not confirm feedback", android.widget.Toast.LENGTH_SHORT).show() }
            finally { pendingFeedback = pendingFeedback - key }
        }
    }
    // A full-player reaction updates the persistent music library without
    // requiring a manual refresh or a second, independent like record.
    LaunchedEffect(owner, collection) {
        MobsterNativeLibrary.postReactions.collect { (viewer, result) ->
            if (viewer != owner || MobsterSession.accountId.value != viewer) return@collect
            val id = result.optString("postId")
            val key = "mobster-audio:$id"
            if (MobsterMusicFeedApi.contentId(key) == null || !result.has("liked")) return@collect
            val previous = feedback[key]
            if (previous != null) feedback = feedback + (key to previous.copy(liked = result.getBoolean("liked")))
            if (collection == "liked" && !result.getBoolean("liked"))
                recommendations = recommendations.filterNot { it.url == key }
        }
    }
    LaunchedEffect(owner,collection,feedRefresh,sessionGeneration) {
        if(collection=="feed" && feedRefresh==0 && snapshotFresh()) {
            feedBusy=false; cachedPreview=false
            return@LaunchedEffect
        }
        val expectedGeneration=sessionGeneration
        val expectedOwner=owner
        val expectedCollection=collection
        val expectedPublication=publicationRevision
        val expectedFeedback=musicFeedbackRevision
        val expectedRemote=remoteMusicRevision
        feedBusy = true; feedError = false; emptyFeedPages = 0; nextCursor = null
        if (collection in setOf("downloads", "playlists", "creators", "open") ||
            (collection != "feed" && !collection.startsWith("creator:") && !collection.startsWith("search:") && owner == null)) {
            feedBusy = false
            return@LaunchedEffect
        }
        val metricStart = MobsterFeedMetrics.now()
        try {
            val page = MobsterMusicFeedApi.page(expectedOwner,null,expectedCollection)
            if(MobsterSession.accountId.value!=expectedOwner || MobsterSession.sessionGeneration.value!=expectedGeneration ||
                collection!=expectedCollection) return@LaunchedEffect
            recommendations = page.tracks; nextCursor = page.cursor; feedback = page.feedback
            verifiedAt=android.os.SystemClock.elapsedRealtime()
            verifiedMarker=MobsterMusicFeedApi.sessionMarker(expectedOwner)
            verifiedPublication=expectedPublication; verifiedFeedback=expectedFeedback; verifiedRemote=expectedRemote
            cachedPreview = false
            MobsterFeedMetrics.page(MobsterFeedMetrics.Surface.MUSIC, false, metricStart, page.tracks.size)
            MobsterFeedMetrics.heap(MobsterFeedMetrics.Surface.MUSIC)
        } catch (e: CancellationException) {
            MobsterFeedMetrics.record(MobsterFeedMetrics.Surface.MUSIC, MobsterFeedMetrics.Metric.PAGE_CANCELLED, 1)
            throw e
        } catch (_: Exception) {
            MobsterFeedMetrics.record(MobsterFeedMetrics.Surface.MUSIC, MobsterFeedMetrics.Metric.PAGE_ERROR, 1)
            feedError = true
        }
        finally { feedBusy = false }
    }
    // External audio is a separate lane: native feedback, cursors and download grants
    // are never applied to third-party tracks.
    val externalWarm=remember(owner,feedRefresh,navigationCache,sessionGeneration) {
        navigationCache?.read("music-external",ExternalMusicNavigationSnapshot::class.java)
            ?.takeIf { feedRefresh==0 && it.fresh(android.os.SystemClock.elapsedRealtime()) }
    }
    var externalTracks by remember(owner,feedRefresh,sessionGeneration) { mutableStateOf(externalWarm?.rows.orEmpty()) }
    var externalPage by remember(owner,feedRefresh,sessionGeneration) { mutableIntStateOf(externalWarm?.page ?: 0) }
    var externalContinuation by remember(owner,feedRefresh,sessionGeneration) { mutableStateOf(externalWarm?.continuation ?: "{}") }
    var externalBusy by remember(owner,feedRefresh,sessionGeneration) { mutableStateOf(false) }
    var externalMore by remember(owner,feedRefresh,sessionGeneration) { mutableStateOf(externalWarm?.more ?: true) }
    var externalError by remember(owner,feedRefresh,sessionGeneration) { mutableStateOf(false) }
    var externalEmpty by remember(owner,feedRefresh,sessionGeneration) { mutableIntStateOf(externalWarm?.emptyPages ?: 0) }
    var externalVerifiedAt by remember(owner,feedRefresh,sessionGeneration) { mutableLongStateOf(externalWarm?.verifiedAt ?: -1) }
    suspend fun loadExternalMusic() {
        if (externalBusy || !externalMore || collection != "feed") return
        externalBusy = true
        externalError = false
        val account = owner
        val generation = feedRefresh
        val accountGeneration=sessionGeneration
        val position = externalPage
        val continuation = externalContinuation
        val existing = externalTracks
        try {
            val raw = withContext(Dispatchers.IO) {
                ensureVidzapPython(context)
                val profile = FeedEngagement.profile(context)
                profile.put("seen_urls", JSONArray(existing.map { it.url }))
                com.chaquo.python.Python.getInstance().getModule("feed_bridge")
                    .callAttr("search_videos", "", 24, position, profile.toString(), "music", continuation).toString()
            }
            if (MobsterSession.accountId.value != account || MobsterSession.sessionGeneration.value!=accountGeneration ||
                collection != "feed" || feedRefresh != generation) return
            val json = JSONObject(raw)
            val rows = json.optJSONArray("videos") ?: JSONArray()
            val found = buildList {
                for (i in 0 until rows.length()) {
                    val item = rows.optJSONObject(i) ?: continue
                    val url = item.optString("url")
                    if (!url.startsWith("https://") || !item.optBoolean("music_track") ||
                        item.optBoolean("is_live") ||
                        MobsterPlaybackRouter.youtubeVideoId(url) != null) continue
                    add(PlayerQueueItem(url = url, title = item.optString("title", "Track"),
                        artist = item.optString("artist").ifBlank { item.optString("uploader") },
                        thumbnail = item.optString("thumbnail"), platform = item.optString("platform"),
                        album = item.optString("album"), genre = item.optString("genre")))
                }
            }
            externalTracks = (existing + found).distinctBy { MobsterFeedIdentity.key(it.url) }
            if(position==0) externalVerifiedAt=android.os.SystemClock.elapsedRealtime()
            externalEmpty = if (externalTracks.size == existing.size) externalEmpty + 1 else 0
            externalContinuation = json.optJSONObject("providerContinuation")?.toString() ?: continuation
            externalPage = position + 1
            externalMore = (json.optBoolean("has_more") || (externalTracks.isEmpty() && externalEmpty < 3)) && externalEmpty < 3
            externalError = externalTracks.isEmpty() && !externalMore
        } catch (e: CancellationException) { throw e }
        catch (_: Exception) { externalError = true }
        finally { externalBusy = false }
    }
    LaunchedEffect(owner, collection, feedRefresh) {
        if (collection == "feed" && externalTracks.isEmpty() && !externalError) {
            // A virtualized list with no rows has no visible lookahead sentinel.
            // Explicitly replenish a cold pool until the first batch or bounded failure.
            repeat(3) {
                if (externalTracks.isNotEmpty() || !externalMore || externalError) return@repeat
                loadExternalMusic()
                if (externalTracks.isEmpty() && externalMore) kotlinx.coroutines.delay(700L * (it + 1))
            }
        }
    }
    fun playExternal(index: Int) {
        val track = externalTracks.getOrNull(index) ?: return
        launchMobsterAudioOrActivity(context, Intent(context, MobsterAudioPlayerActivity::class.java)
            .putExtra(VideoRequest.EXTRA_PLAYER_URL, track.url)
            .putExtra(VideoRequest.EXTRA_PLAYER_TITLE, track.title)
            .putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, track.thumbnail)
            .putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, track.platform)
            .putExtra(MobsterAudioPlayerActivity.EXTRA_ARTIST, track.artist)
            .putExtra(MobsterAudioPlayerActivity.EXTRA_ALBUM, track.album)
            .putExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON,
                encodeMusicSourceQueue(externalTracks.drop(index + 1))))
    }
    fun playRecommended(index: Int) {
        if (cachedPreview) return
        val track = recommendations.getOrNull(index) ?: return
        launchMobsterAudioOrActivity(context, Intent(context, MobsterAudioPlayerActivity::class.java)
            .putExtra(VideoRequest.EXTRA_PLAYER_URL, track.url)
            .putExtra(VideoRequest.EXTRA_PLAYER_TITLE, track.title)
            .putExtra(MobsterAudioPlayerActivity.EXTRA_ARTIST, track.artist)
            .putExtra(MobsterAudioPlayerActivity.EXTRA_CREATOR_ID, track.channelId)
            .putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, track.thumbnail)
            .putExtra(MobsterAudioPlayerActivity.EXTRA_FEED_QUEUE, MobsterMusicFeedApi.encodeQueue(recommendations.drop(index + 1))))
    }
    LaunchedEffect(context) {
        while (true) {
            tracks = withContext(Dispatchers.IO) { loadMobsterSavedMedia(context, audioOnly = true).filter(::isMobsterAudio) }
            loading = false
            delay(5000)
        }
    }
    fun search() {
        context.startActivity(DiscoverySearchActivity.createIntent(context, musicQuery.trim(), "Music"))
    }
    fun play(index: Int, list: List<SavedMediaItem> = tracks) {
        val track = list.getOrNull(index) ?: return
        launchMobsterAudioOrActivity(context, mobsterLocalAudioIntent(context, track, list.drop(index + 1)))
    }
    fun mutatePlaylist(action: String, id: String, name: String? = null, track: String? = null) {
        val account = owner ?: return
        if (playlistBusy) return
        val selected = collection
        playlistBusy = true
        scope.launch {
            try {
                MobsterMusicFeedApi.changePlaylist(account, action, id, name, track)
                if (MobsterSession.accountId.value != account) return@launch
                if (action == "delete" && collection == "playlist:" + id) collection = "playlists"
                if (action == "remove" && selected == "playlist:" + id && collection == selected)
                    recommendations = recommendations.filterNot { it.url == track }
                playlistRefresh++
                addTrack = null; naming = false; deletePlaylist = null
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { android.widget.Toast.makeText(context, "Playlist change failed", android.widget.Toast.LENGTH_SHORT).show() }
            finally { playlistBusy = false }
        }
    }
    if (naming) AlertDialog(onDismissRequest = { if (!playlistBusy) naming = false },
        title = { Text(if (editPlaylist == null) "New playlist" else "Rename playlist") },
        text = { OutlinedTextField(playlistName, { playlistName = it.take(100) }, singleLine = true, label = { Text("Name") }) },
        confirmButton = { TextButton(enabled = !playlistBusy && playlistName.isNotBlank(), onClick = {
            val editing = editPlaylist
            mutatePlaylist(if (editing == null) "create" else "rename",
                editing?.id ?: java.util.UUID.randomUUID().toString(), playlistName.trim())
        }) { Text("Save") } },
        dismissButton = { TextButton(enabled = !playlistBusy, onClick = { naming = false }) { Text("Cancel") } })
    deletePlaylist?.let { target ->
        AlertDialog(onDismissRequest = { if (!playlistBusy) deletePlaylist = null }, title = { Text("Delete playlist?") },
            text = { Text(target.name) }, confirmButton = { TextButton(enabled = !playlistBusy,
                onClick = { mutatePlaylist("delete", target.id) }) { Text("Delete") } },
            dismissButton = { TextButton(onClick = { deletePlaylist = null }) { Text("Cancel") } })
    }
    addTrack?.let { target ->
        AlertDialog(onDismissRequest = { if (!playlistBusy) addTrack = null }, title = { Text("Add to playlist") },
            text = { Column {
                if (playlistBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (playlistError) Text("Could not load playlists")
                if (!playlistBusy && playlists.isEmpty()) Text("Create a playlist in the Playlists tab first.")
                LazyColumn(Modifier.heightIn(max = 300.dp)) {
                    itemsIndexed(playlists, key = { _, p -> p.id }) { _, p ->
                        TextButton(enabled = !playlistBusy, onClick = { mutatePlaylist("add", p.id, track = target.url) }) { Text(p.name) }
                    }
                }
            } }, confirmButton = { TextButton(enabled = !playlistBusy, onClick = { addTrack = null }) { Text("Close") } })
    }
    val musicAnchorIndex = navigationSnapshot?.let {
        MobsterFeedRestore.index(it.rows, it.anchor) { row -> row.url } + if (it.anchor == null) 0 else 4
    } ?: 0
    val feedListState = key(owner, collection) {
        rememberLazyListState(musicAnchorIndex, navigationSnapshot?.offset ?: 0)
    }
    var restoreMusicAnchor by remember(owner, collection) { mutableStateOf(navigationSnapshot != null) }
    LaunchedEffect(feedBusy, cachedPreview, collection) {
        if (restoreMusicAnchor && !feedBusy && !cachedPreview) {
            restoreMusicAnchor = false
            val anchor = navigationSnapshot?.anchor
            val found = recommendations.indexOfFirst { it.url == anchor }
            if (feedListState.firstVisibleItemIndex == musicAnchorIndex) {
                feedListState.scrollToItem(if (found < 0) 0 else found + 4,
                    if (found < 0) 0 else navigationSnapshot?.offset ?: 0)
            }
        }
    }
    val snapshotCollection = collection
    DisposableEffect(navigationCache, owner, snapshotCollection) {
        onDispose {
            if (snapshotCollection == "feed" && !cachedPreview && recommendations.isNotEmpty()) {
                val anchor = feedListState.layoutInfo.visibleItemsInfo.firstOrNull { visible ->
                    recommendations.any { it.url == visible.key }
                }?.key as? String
                val safeRows = MobsterFeedRestore.window(recommendations.filter {
                    MobsterMusicFeedApi.contentId(it.url) != null
                }, anchor) { it.url }.map { it.copy(thumbnail = "", nativeDownloadAccount=it.nativeDownloadAccount?.takeIf { id -> id==owner }) }
                if (safeRows.isNotEmpty()) navigationCache?.write("music", MusicNavigationSnapshot(
                    safeRows, anchor?.takeIf { value -> safeRows.any { it.url == value } },
                    if (anchor == feedListState.layoutInfo.visibleItemsInfo.firstOrNull()?.key)
                        feedListState.firstVisibleItemScrollOffset else 0,nextCursor.takeIf { safeRows.size==recommendations.size },feedback.filterKeys { id -> safeRows.any { it.url==id } },
                    verifiedAt.takeIf { safeRows.size==recommendations.size &&
                        (owner==null || safeRows.all { feedback.containsKey(it.url) }) } ?: -1,verifiedMarker,verifiedPublication,verifiedFeedback,verifiedRemote))
            }
            if(snapshotCollection=="feed" && externalTracks.isNotEmpty() && !externalBusy && !externalError &&
                externalTracks.size<=MobsterFeedRestore.MAX_ROWS && externalContinuation.length<=65536 && externalTracks.all { MobsterFeedRestore.publicPage(it.url) }) {
                val safe=externalTracks.map { it.copy(thumbnail=MobsterFeedRestore.publicArtwork(it.thumbnail),
                    channelUrl="",contentContext=null,nativeDownloadAccount=null) }
                navigationCache?.write("music-external",ExternalMusicNavigationSnapshot(safe,externalPage,
                    externalContinuation,externalMore,externalEmpty,externalVerifiedAt))
            }
        }
    }
    MobsterFeedCheckpoint(Pair(owner, collection), navigationCache != null && collection == "feed") {
        if (!cachedPreview && !feedBusy && recommendations.isNotEmpty() && collection == "feed") {
            val visible = feedListState.layoutInfo.visibleItemsInfo.firstOrNull { info -> recommendations.any { it.url == info.key } }
            navigationCache?.disk?.write("music", MobsterFeedDiskStore.Snapshot(
                recommendations.map { row -> MobsterFeedDiskStore.Row(row.url, row.title, row.artist, "Mobster") },
                visible?.key as? String, if (visible?.index == feedListState.firstVisibleItemIndex)
                    feedListState.firstVisibleItemScrollOffset else 0, 0))
        }
    }
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    var resumed by remember(lifecycle) { mutableStateOf(lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) }
    DisposableEffect(lifecycle) {
        val observer = androidx.lifecycle.LifecycleEventObserver { _, _ ->
            resumed = lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    MobsterArtworkLookahead(resumed && collection !in setOf("downloads", "playlists", "creators", "open"),
        Triple(owner, collection, feedRefresh), 192, 192) {
        val keys = feedListState.layoutInfo.visibleItemsInfo.mapNotNull { it.key as? String }.toSet()
        val last = recommendations.indexOfLast { it.url in keys }
        if (last < 0) emptyList() else MobsterArtworkBudget.upcoming(last, recommendations.size, 6)
            .mapNotNull { recommendations.getOrNull(it)?.thumbnail }
    }
    var stagedMusic by remember(owner, collection, feedRefresh) { mutableStateOf<MobsterStagedBatch<PlayerQueueItem>?>(null) }
    var stagedFeedback by remember(owner, collection, feedRefresh) { mutableStateOf<Map<String, MobsterMusicFeedApi.Feedback>>(emptyMap()) }
    var stagingBusy by remember { mutableStateOf(false) }
    MobsterStagingPoll(Triple(owner, collection, feedRefresh), resumed && collection == "feed",
        eligible = {
            val batch = stagedMusic
            if (batch != null && !MobsterFeedStaging.fresh(android.os.SystemClock.elapsedRealtime(), batch.issued, false)) {
                stagedMusic = null
                stagedFeedback = emptyMap()
            }
            !feedBusy && !feedError && !cachedPreview && !stagingBusy && stagedMusic == null &&
                recommendations.isNotEmpty() && MobsterAudioWarmupPolicy.networkAllowed(context)
        }) {
        val account = owner
        val generation = feedRefresh
        stagingBusy = true
        try {
            val result = MobsterMusicFeedApi.page(account, null, "feed", preview = true)
            if (MobsterSession.accountId.value == account && collection == "feed" && feedRefresh == generation && resumed) {
                val rows = MobsterFeedStaging.unseen(result.tracks, recommendations) { it.url }
                if (rows.isNotEmpty()) {
                    stagedFeedback = result.feedback.filterKeys { key -> rows.any { it.url == key } }
                    stagedMusic = MobsterStagedBatch(rows)
                }
            }
        } finally { stagingBusy = false }
    }
    MobsterAutomaticTail(feedListState, Triple(owner, collection, feedRefresh), MobsterFeedLookahead.MUSIC,
        candidate = {
            if (resumed && collection !in setOf("downloads", "playlists", "creators", "open") &&
                !feedBusy && !feedError && !stagingBusy) nextCursor else null
        }) { cursor ->
        val account = owner
        val selected = collection
        val generation = feedRefresh
        feedBusy = true
        val metricStart = MobsterFeedMetrics.now()
        try {
            val page = MobsterMusicFeedApi.page(account, cursor, selected)
            if (MobsterSession.accountId.value == account && collection == selected && feedRefresh == generation) {
                val before = recommendations.size
                recommendations = (recommendations + page.tracks).distinctBy { it.url }
                nextCursor = page.cursor.takeUnless { it == cursor }
                emptyFeedPages = MobsterFeedIdentity.noGrowth(before, recommendations.size, emptyFeedPages)
                if (emptyFeedPages >= 3 && nextCursor != null) feedError = true
                feedback = feedback + page.feedback
                MobsterFeedMetrics.page(MobsterFeedMetrics.Surface.MUSIC, true, metricStart, (recommendations.size - before).coerceAtLeast(0))
                MobsterFeedMetrics.heap(MobsterFeedMetrics.Surface.MUSIC)
            }
        } catch (e: CancellationException) {
            MobsterFeedMetrics.record(MobsterFeedMetrics.Surface.MUSIC, MobsterFeedMetrics.Metric.PAGE_CANCELLED, 1)
            throw e
        } catch (_: Exception) {
            MobsterFeedMetrics.record(MobsterFeedMetrics.Surface.MUSIC, MobsterFeedMetrics.Metric.PAGE_ERROR, 1)
            feedError = true
        }
        finally { feedBusy = false }
    }
    MobsterAutomaticTail(feedListState, Triple(owner, collection, feedRefresh), MobsterFeedLookahead.MUSIC,
        candidate = {
            if (resumed && collection == "feed" && !externalBusy && !externalError &&
                externalMore) externalPage else null
        }) { loadExternalMusic() }
    MobsterAutomaticTail(feedListState, Triple(owner, submittedCreatorQuery, creatorRefresh), 6,
        candidate = { if (resumed && collection == "creators" && !creatorBusy && !creatorError) creatorCursor else null }) { cursor ->
        val account = owner
        val query = submittedCreatorQuery
        creatorBusy = true
        try {
            val page = MobsterMusicFeedApi.creators(account, query, cursor)
            if (MobsterSession.accountId.value == account && collection == "creators" && submittedCreatorQuery == query) {
                creatorRows = (creatorRows + page.creators).distinctBy { it.id }
                creatorCursor = page.cursor.takeUnless { it == cursor }
            }
        } catch (e: CancellationException) { throw e }
        catch (_: Exception) { creatorError = true }
        finally { creatorBusy = false }
    }
    // The external provider has a much smaller shared quota. Do not warm pages
    // speculatively: request only once the user actually reaches its last row.
    suspend fun loadOpenContinuation(cursor: MobsterProviderFeedApi.Continuation?) {
        val account = owner
        val query = openSubmitted
        val generation = openRefresh
        openBusy = true
        openError = false
        openRestartRequired = false
        openFailedCursor = cursor
        try {
            val page = MobsterMusicFeedApi.openMusic(account, query, cursor)
            if (MobsterSession.accountId.value == account && collection == "open" &&
                openSubmitted == query && openRefresh == generation) {
                val before = openRows.size
                openRows = (openRows + page.tracks).distinctBy { it.id }
                openNext = page.cursor
                openNoGrowth = MobsterFeedIdentity.noGrowth(before,openRows.size,openNoGrowth)
                if (openNoGrowth >= 3 && openNext != null) {
                    openError = true
                    openRestartRequired = true
                }
            }
        } catch (e: CancellationException) { throw e }
        catch (e: AccountError) { openError = true; openRestartRequired = e.status in setOf(400,401) }
        catch (_: Exception) { openError = true }
        finally { openBusy = false }
    }
    MobsterAutomaticTail(feedListState, Triple(owner, collection, Triple(openSubmitted, openRefresh, openRetry)), 1,
        candidate = { if (resumed && collection == "open" && !openBusy && !openError) openNext else null }) { cursor ->
        loadOpenContinuation(cursor)
    }
    val rootCollections = setOf("feed", "saved", "recent", "liked", "playlists")
    val isRootMusic = collection in rootCollections
    var lastRootCollection by remember(owner) { mutableStateOf("feed") }
    val reportRoot by rememberUpdatedState(onRootSurfaceChanged)
    LaunchedEffect(collection) { if (isRootMusic) lastRootCollection = collection }
    DisposableEffect(isRootMusic) {
        reportRoot(isRootMusic)
        onDispose { reportRoot(true) }
    }
    fun closeMusicDetail() {
        collection = when {
            collection.startsWith("creator:") -> "creators"
            collection.startsWith("playlist:") -> "playlists"
            else -> lastRootCollection
        }
    }
    BackHandler(enabled = !isRootMusic) { closeMusicDetail() }

    Box(Modifier.fillMaxSize()) {
    LazyColumn(Modifier.fillMaxSize(), state = feedListState, contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 4.dp, bottom = 72.dp + navigationTailClearance),
        verticalArrangement = Arrangement.spacedBy(4.dp)) {
        item {
            if (isRootMusic) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Row(Modifier.weight(1f).horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        MobsterUnderlineTab("Discover", collection == "feed") { collection = "feed" }
                        MobsterUnderlineTab("Library", collection in setOf("saved", "recent", "liked")) {
                            collection = "saved"
                        }
                        MobsterUnderlineTab("Playlists", collection == "playlists") { collection = "playlists" }
                    }
                    IconButton(onClick = onDownloads) { Icon(Icons.Outlined.Download, "Downloads") }
                }
            } else {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = ::closeMusicDetail) { Icon(Icons.Outlined.ArrowBack, "Back") }
                    Text(when {
                        collection == "creators" -> "Music creators"
                        collection == "downloads" -> "Offline music"
                        collection == "open" -> "Source catalogue"
                        collection.startsWith("creator:") -> creatorTitle.ifBlank { "Creator tracks" }
                        collection.startsWith("playlist:") -> activePlaylist?.name ?: "Playlist"
                        else -> "Search results"
                    }, Modifier.weight(1f), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
                }
            }
        }
        item {
                if (collection == "feed") {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        TextButton(onClick = ::search) { Text("Find music") }
                        Spacer(Modifier.weight(1f))
                        var browseMenu by remember { mutableStateOf(false) }
                        Box {
                            IconButton(onClick = { browseMenu = true }) { Icon(Icons.Outlined.MoreVert, "Browse music") }
                            DropdownMenu(expanded = browseMenu, onDismissRequest = { browseMenu = false }) {
                                DropdownMenuItem(text = { Text("Music creators") }, onClick = { browseMenu = false; collection = "creators" })
                                DropdownMenuItem(text = { Text("Offline music") }, onClick = { browseMenu = false; collection = "downloads" })
                                DropdownMenuItem(text = { Text("Source catalogue") }, onClick = { browseMenu = false; collection = "open" })
                            }
                        }
                    }
                } else if (collection in setOf("saved", "recent", "liked")) {
                    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        listOf("saved" to "Saved", "recent" to "Recent", "liked" to "Liked",
                            "downloads" to "Offline").forEach { (key, label) ->
                            MobsterUnderlineTab(label, collection == key) { collection = key }
                        }
                    }
                }
        }
        if (collection == "open") {
            item {
                Text("Reference links only. These tracks are not available in the native player until a playable, authorized audio source is verified.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(openQuery, { openQuery = it.take(100) }, Modifier.weight(1f),
                        singleLine = true, label = { Text("Find open music") })
                    TextButton(enabled = !openBusy && openQuery.trim().length >= 2, onClick = {
                        openSubmitted = openQuery.trim(); openRefresh++
                    }) { Text("Search") }
                }
                if (openBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (openError) TextButton(enabled = !openBusy && resumed, onClick = {
                    if (openRestartRequired) openRefresh++
                    else {
                        openBusy = true
                        scope.launch { loadOpenContinuation(openFailedCursor); openRetry++ }
                    }
                }) { Text(if (openRestartRequired) "Refresh discovery" else "Source unavailable · Retry") }
                else if (!openBusy && openSubmitted.isNotBlank() && openRows.isEmpty() && openNext == null) Text("No matching tracks")
            }
            itemsIndexed(openRows, key = { _, track -> track.id }) { _, track ->
                Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Icon(Icons.Outlined.MusicNote, null)
                    Column(Modifier.weight(1f)) {
                        Text(track.title, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleSmall)
                        Text(track.creator, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        TextButton(onClick = { openSource(track.licenseUrl) }) { Text(track.license + " · " + track.source) }
                    }
                    TextButton(onClick = { openSource(track.sourcePage) }) { Text("View source") }
                }
            }
            if (openBusy && openRows.isNotEmpty()) item { LinearProgressIndicator(Modifier.fillMaxWidth()) }
        }
        if (collection == "creators") {
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(creatorQuery, { creatorQuery = it.take(100) }, Modifier.weight(1f),
                        singleLine = true, label = { Text("Search creators") })
                    TextButton(enabled = !creatorBusy, onClick = {
                        submittedCreatorQuery = creatorQuery.trim(); creatorRefresh++
                    }) { Text("Search") }
                }
                if (creatorBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (creatorError) TextButton(onClick = { creatorRefresh++ }) { Text("Retry") }
                else if (!creatorBusy && creatorRows.isEmpty()) Text("No published music creators found")
            }
            itemsIndexed(creatorRows, key = { _, creator -> creator.id }) { _, creator ->
                Row(Modifier.fillMaxWidth().clickable {
                    creatorTitle = creator.name; collection = "creator:" + creator.id
                }.padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Surface(Modifier.size(44.dp), shape = CircleShape, color = MaterialTheme.colorScheme.surfaceVariant) {
                        Box(contentAlignment = Alignment.Center) { Icon(Icons.Outlined.PersonOutline, null) }
                    }
                    Text(creator.name, Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
                    Text("Tracks", style = MaterialTheme.typography.labelMedium)
                }
            }
            if (creatorBusy && creatorRows.isNotEmpty()) item { LinearProgressIndicator(Modifier.fillMaxWidth()) }
        }
        if (collection == "playlists") {
            item {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text("Playlists", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
                    if (owner != null) TextButton(enabled = !playlistBusy, onClick = {
                        editPlaylist = null; playlistName = ""; naming = true
                    }) { Text("New") }
                }
                if (owner == null) TextButton(onClick = { context.startActivity(Intent(context, MobsterAuthenticationActivity::class.java)) }) { Text("Sign in") }
                if (playlistBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (playlistError) TextButton(onClick = { playlistRefresh++ }) { Text("Retry") }
                else if (!playlistBusy && owner != null && playlists.isEmpty()) Text("No playlists yet")
            }
            itemsIndexed(playlists, key = { _, p -> p.id }) { _, p ->
                Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), verticalAlignment = Alignment.CenterVertically) {
                    Row(Modifier.weight(1f).clickable { collection = "playlist:" + p.id }, verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Outlined.QueueMusic, null, Modifier.size(22.dp))
                        Text(p.name, Modifier.weight(1f).padding(horizontal = 12.dp), maxLines = 2,
                            style = MaterialTheme.typography.bodyLarge)
                    }
                    var playlistMenu by remember(p.id) { mutableStateOf(false) }
                    Box {
                        IconButton(enabled = !playlistBusy, onClick = { playlistMenu = true }) { Icon(Icons.Outlined.MoreVert, "Playlist actions") }
                        DropdownMenu(expanded = playlistMenu, onDismissRequest = { playlistMenu = false }) {
                            DropdownMenuItem(text = { Text("Rename") }, onClick = { playlistMenu = false; editPlaylist = p; playlistName = p.name; naming = true })
                            DropdownMenuItem(text = { Text("Delete") }, onClick = { playlistMenu = false; deletePlaylist = p })
                        }
                    }
                }
            }
        }
        if (collection !in setOf("downloads", "playlists", "creators", "open")) {
        item {
            Row(Modifier.fillMaxWidth().padding(top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(when (collection) { "recent" -> "Recently played"; "saved" -> "Saved tracks"; "liked" -> "Liked tracks"; else -> if (collection.startsWith("playlist:")) activePlaylist?.name ?: "Playlist" else if (collection.startsWith("creator:")) creatorTitle.ifBlank { "Creator tracks" } else if (collection.startsWith("search:")) "Search results" else "For you" }, Modifier.weight(1f), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                if (collection.startsWith("search:")) TextButton(onClick = { collection = "feed" }) { Text("Clear") }
                TextButton(onClick = { feedRefresh++ }, enabled = !feedBusy) { Text("Refresh") }
            }
            if (feedBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (cachedPreview) Text("Saved preview · updating tracks", style = MaterialTheme.typography.labelSmall)
            if (feedError) Text("Music feed unavailable", color = MaterialTheme.colorScheme.onSurfaceVariant)
            else if (owner == null && collection != "feed" && !collection.startsWith("creator:") && !collection.startsWith("search:")) {
                TextButton(onClick = { context.startActivity(Intent(context, MobsterAuthenticationActivity::class.java)) }) { Text("Sign in to your music library") }
            } else if (!feedBusy && recommendations.isEmpty() && (collection != "feed" || (!externalBusy && externalTracks.isEmpty()))) {
                Text(if (collection == "feed") "No published tracks yet" else if (collection.startsWith("search:")) "No matching Mobster tracks" else "No tracks yet", color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (collection.startsWith("search:") || collection == "feed") {
                    TextButton(onClick = ::search) { Text("Find music") }
                    TextButton(onClick = {
                        openQuery = musicQuery.trim()
                        openSubmitted = openQuery
                        collection = "open"
                    }) { Text("Browse source catalogue") }
                }
            }
        }
        if (collection == "feed") {
            item(key = "music-featured") {
                val featured = MusicSourceDiscovery.quickPicks(
                    recommendations.mapIndexed { index, track -> Triple(track, true, index) },
                    externalTracks.mapIndexed { index, track -> Triple(track, false, index) },
                    limit = 10,
                    key = { MobsterFeedIdentity.key(it.first.url) }
                )
                if (featured.isNotEmpty()) {
                    val (lead, leadNative, leadIndex) = featured.first()
                    Surface(Modifier.fillMaxWidth().aspectRatio(1.85f).clickable(enabled = !leadNative || !cachedPreview) {
                        if (leadNative) playRecommended(leadIndex) else playExternal(leadIndex)
                    }, shape = RoundedCornerShape(14.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
                        Box {
                            val coverModel = musicArtworkModel(lead.url, lead.thumbnail)
                            if (coverModel != null) coil.compose.AsyncImage(coverModel, lead.title,
                                Modifier.fillMaxSize(), contentScale = androidx.compose.ui.layout.ContentScale.Crop)
                            else Icon(Icons.Outlined.MusicNote, null, Modifier.align(Alignment.Center).size(60.dp))
                            Box(Modifier.fillMaxSize().background(androidx.compose.ui.graphics.Brush.verticalGradient(
                                0.70f to androidx.compose.ui.graphics.Color.Transparent,
                                1f to androidx.compose.ui.graphics.Color.Black.copy(alpha = .22f))))

                        }
                    }
                    Text(lead.title, Modifier.padding(top = 12.dp), maxLines = 2,
                        overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleLarge,
                        fontWeight = FontWeight.SemiBold)
                    Text(lead.artist.ifBlank { lead.uploader }, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    // The actual native/external track rows below retain queue and download actions.
                    // Do not repeat the same quick-pick tracks in a second list.

                } else if (feedBusy || externalBusy) {
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        repeat(2) {
                            Surface(Modifier.weight(1f).aspectRatio(1f), shape = RoundedCornerShape(14.dp),
                                color = MaterialTheme.colorScheme.surfaceVariant) {}
                        }
                    }
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { collection = "recent" }, modifier = Modifier.weight(1f)) { Text("Recently played") }
                    OutlinedButton(onClick = { collection = "downloads" }, modifier = Modifier.weight(1f)) { Text("Offline music") }
                }
                if (recommendations.isNotEmpty()) Text("Recommended songs", Modifier.padding(top = 16.dp),
                    style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            }
        }
        itemsIndexed(recommendations, key = { _, track -> track.url }) { index, track ->
            Column {
            Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).clickable(enabled = !cachedPreview) { playRecommended(index) }.padding(vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Surface(Modifier.size(48.dp), shape = RoundedCornerShape(8.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
                    val coverModel = musicArtworkModel(track.url, track.thumbnail)
                    if (coverModel != null) coil.compose.AsyncImage(coverModel, null,
                        Modifier.fillMaxSize(), contentScale = androidx.compose.ui.layout.ContentScale.Crop)
                    else Box(contentAlignment = Alignment.Center) { Icon(Icons.Outlined.MusicNote, null) }
                }
                Column(Modifier.weight(1f)) {
                    Text(track.title, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleSmall)
                    if (track.artist.isNotBlank()) Text(track.artist, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    val markers = feedback[track.url]?.let { state -> listOfNotNull(
                        "Liked".takeIf { state.liked }, "Saved".takeIf { state.saved }, "Not interested".takeIf { state.hidden }) }.orEmpty()
                    if (markers.isNotEmpty()) Text(markers.joinToString(" · "), style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
                }
                val confirmed = feedback[track.url]
                val state = confirmed ?: MobsterMusicFeedApi.Feedback()
                var menu by remember(track.url) { mutableStateOf(false) }
                Box {
                    IconButton(enabled = !cachedPreview && track.url !in pendingFeedback && !feedBusy, onClick = { menu = true }) { Icon(Icons.Outlined.MoreVert, "Track actions") }
                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                        DropdownMenuItem(text = { Text("Play next") }, onClick = {
                            menu = false; enqueueMusicFromUi(context, track, owner, true) { playRecommended(index) }
                        })
                        DropdownMenuItem(text = { Text("Add to queue") }, onClick = {
                            menu = false; enqueueMusicFromUi(context, track, owner, false) { playRecommended(index) }
                        })
                        if (track.channelId.isNotBlank()) DropdownMenuItem(text = { Text("View creator") }, onClick = {
                            menu = false; creatorTitle = track.artist; collection = "creator:" + track.channelId
                        })
                        if (!cachedPreview && owner != null && track.nativeDownloadAccount == owner) DropdownMenuItem(text = { Text("Download audio") }, onClick = {
                            menu = false
                            val account = track.nativeDownloadAccount
                            if (account != null) scope.launch { NativeMusicDownload.enqueueWithFeedback(context, track, account) }
                        })
                        if (owner != null) DropdownMenuItem(text = { Text("Add to playlist") }, onClick = {
                            menu = false; addTrack = track
                        })
                        if (collection.startsWith("playlist:")) DropdownMenuItem(text = { Text("Remove from playlist") }, onClick = {
                            menu = false; mutatePlaylist("remove", collection.removePrefix("playlist:"), track = track.url)
                        })
                        if (confirmed == null) DropdownMenuItem(text = { Text("Retry track actions") }, onClick = {
                            menu = false
                            val account = owner
                            val selected = collection
                            val key = track.url
                            pendingFeedback = pendingFeedback + key
                            scope.launch {
                                try {
                                    val updated = MobsterMusicFeedApi.feedback(account, listOf(key))
                                    if (MobsterSession.accountId.value == account && collection == selected)
                                        feedback = feedback + updated
                                } catch (e: CancellationException) { throw e }
                                catch (_: Exception) {
                                    android.widget.Toast.makeText(context, "Track actions unavailable", android.widget.Toast.LENGTH_SHORT).show()
                                } finally { pendingFeedback = pendingFeedback - key }
                            }
                        })
                        DropdownMenuItem(enabled = confirmed != null, text = { Text(if (state.liked) "Unlike" else "Like") }, onClick = {
                            menu = false; updateFeedback(track, if (state.liked) "unlike" else "like")
                        })
                        DropdownMenuItem(enabled = confirmed != null, text = { Text(if (state.saved) "Remove from saved" else "Save track") }, onClick = {
                            menu = false; updateFeedback(track, if (state.saved) "unsave" else "save")
                        })
                        DropdownMenuItem(enabled = confirmed != null, text = { Text(if (state.hidden) "Undo not interested" else "Not interested") }, onClick = {
                            menu = false; updateFeedback(track, if (state.hidden) "undo_not_interested" else "not_interested")
                        })
                    }
                }
            }
            }
        }
        if (collection == "feed") {
            if (externalTracks.isNotEmpty()) item(key = "external-music-heading") {
                Text("Discover music", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            }
            itemsIndexed(externalTracks, key = { _, track -> "external:" + track.url }) { index, track ->
                Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).clickable { playExternal(index) }.padding(vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Surface(Modifier.size(48.dp), shape = RoundedCornerShape(8.dp),
                        color = MaterialTheme.colorScheme.surfaceVariant) {
                        val coverModel = musicArtworkModel(track.url, track.thumbnail)
                        if (coverModel != null) coil.compose.AsyncImage(coverModel, null,
                            Modifier.fillMaxSize(), contentScale = androidx.compose.ui.layout.ContentScale.Crop)
                        else Box(contentAlignment = Alignment.Center) { Icon(Icons.Outlined.MusicNote, null) }
                    }
                    Column(Modifier.weight(1f)) {
                        Text(track.title, maxLines = 2, overflow = TextOverflow.Ellipsis,
                            style = MaterialTheme.typography.titleSmall)
                        Text(listOf(track.artist, track.platform).filter { it.isNotBlank() }.joinToString(" · "),
                            maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
                    }
                    var queueMenu by remember(track.url) { mutableStateOf(false) }
                    Box {
                        IconButton(onClick = { queueMenu = true }) { Icon(Icons.Outlined.MoreVert, "Queue actions") }
                        DropdownMenu(expanded = queueMenu, onDismissRequest = { queueMenu = false }) {
                            DropdownMenuItem(text = { Text("Play next") }, onClick = {
                                queueMenu = false; enqueueMusicFromUi(context, track, owner, true) { playExternal(index) }
                            })
                            DropdownMenuItem(text = { Text("Add to queue") }, onClick = {
                                queueMenu = false; enqueueMusicFromUi(context, track, owner, false) { playExternal(index) }
                            })
                        }
                    }
                }
            }
            if (externalBusy) item { LinearProgressIndicator(Modifier.fillMaxWidth()) }
            if (externalError || (!externalMore && externalTracks.isEmpty())) item {
                TextButton(enabled = !externalBusy, onClick = {
                    externalMore = true; externalEmpty = 0; externalError = false
                    scope.launch { loadExternalMusic() }
                }) { Text("Retry music discovery") }
            }
        }
        if (feedBusy && recommendations.isNotEmpty()) item { LinearProgressIndicator(Modifier.fillMaxWidth()) }
        }
        if (collection == "downloads") {
        item {
            Row(Modifier.fillMaxWidth().padding(top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("Downloaded tracks", Modifier.weight(1f), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                if (tracks.isNotEmpty()) Text(tracks.size.toString(), color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (tracks.isNotEmpty()) Row(Modifier.fillMaxWidth().padding(top = 8.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Button(onClick = { play(0) }, modifier = Modifier.weight(1f)) { Text("Play all") }
                OutlinedButton(onClick = { play(0, tracks.shuffled()) }, modifier = Modifier.weight(1f)) { Text("Shuffle") }
            }
            if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
            else if (tracks.isEmpty()) {
                Text("No downloaded tracks", Modifier.padding(vertical = 12.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
                TextButton(onClick = ::search) { Text("Find music") }
            }
        }
        itemsIndexed(tracks, key = { _, item -> item.uri.toString() }) { index, item ->
            val localMetadata by produceState<LocalMusicMetadata?>(null, item.uri) {
                value = withContext(Dispatchers.IO) { readLocalMusicMetadata(context, item.uri) }
            }
            Row(Modifier.fillMaxWidth().clickable { play(index) }.padding(vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Surface(Modifier.size(48.dp), shape = RoundedCornerShape(8.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
                    val artwork = localMetadata?.artwork
                    if (artwork != null) coil.compose.AsyncImage(artwork, null, Modifier.fillMaxSize(),
                        contentScale = androidx.compose.ui.layout.ContentScale.Crop)
                    else Box(contentAlignment = Alignment.Center) { Icon(Icons.Outlined.MusicNote, null) }
                }
                Column(Modifier.weight(1f)) {
                    Text(localMetadata?.title?.takeIf { it.isNotBlank() } ?: item.name.substringBeforeLast('.'),
                        style = MaterialTheme.typography.titleMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(localMetadata?.artist?.takeIf { it.isNotBlank() } ?: item.name.substringAfterLast('.', "").uppercase(),
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        }
    }
    stagedMusic?.let { batch ->
        MobsterNewContentBanner(batch.rows.size, !feedBusy && !stagingBusy,
            onShow = {
                stagedMusic = null
                if (MobsterFeedStaging.fresh(android.os.SystemClock.elapsedRealtime(), batch.issued, false)) {
                    val rows = MobsterFeedStaging.unseen(batch.rows, recommendations) { it.url }
                    if (rows.isNotEmpty()) {
                        val first = recommendations.size + 4
                        recommendations = recommendations + rows
                        feedback = feedback + stagedFeedback
                        scope.launch { feedListState.scrollToItem(first) }
                    }
                }
                stagedFeedback = emptyMap()
            }, onDismiss = { stagedMusic = null; stagedFeedback = emptyMap() },
            modifier = Modifier.align(Alignment.TopCenter).padding(top = 12.dp), noun = "tracks")
    }
    }
}
