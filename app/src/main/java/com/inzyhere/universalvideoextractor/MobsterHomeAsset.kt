package com.inzyhere.universalvideoextractor

import android.content.Intent
import android.net.Uri
import android.text.format.DateUtils
import android.widget.Toast
import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ThumbDown
import androidx.compose.material.icons.filled.ThumbUp
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.material.icons.filled.Bookmark
import androidx.compose.ui.draw.clip
import coil.compose.AsyncImage
import coil.request.CachePolicy
import coil.request.ImageRequest
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.time.Instant
import java.util.UUID

internal object MobsterHomePublication {
    private val changes = MutableStateFlow(0L)
    val revision = changes.asStateFlow()
    fun published() { changes.value++ }
}

internal fun relativePostTime(stamp: String): String = runCatching {
    DateUtils.getRelativeTimeSpanString(Instant.parse(stamp).toEpochMilli(),
        System.currentTimeMillis(), DateUtils.MINUTE_IN_MILLIS, DateUtils.FORMAT_ABBREV_RELATIVE).toString()
}.getOrDefault("")

private fun JSONObject.valueOrEmpty(key: String) = if (isNull(key)) "" else optString(key)
private val fileTitle = Regex("""(?i).*\.(jpe?g|png|gif|webp|mp4|webm|mp3|mov|m4a|wav)$""")

/** One representation across ranked feed, creator pages and community. */
internal class NativePost(val row: JSONObject, private val exposureOwner:String?=null,
                          private val exposureToken:String?=null) {
    val asset = row.optString("sourceType") == "catalogue_asset" || row.has("assetId")
    val id = UUID.fromString(row.optString("postId").takeUnless { asset }
        ?: row.optString("contentId", row.optString("assetId"))).toString()
    val kind = row.optString("mediaType", row.optString("postType", "text"))
    val creatorId = row.optString("authorId", row.optString("creatorId"))
    val creator = row.valueOrEmpty("username").takeIf { it.isNotBlank() && !it.startsWith("m_") }?.let { "@$it" }
        ?: row.valueOrEmpty("displayName").ifBlank { row.valueOrEmpty("creatorName") }
            .takeUnless { it.isBlank() || it.startsWith("m_") } ?: "Mobster member"
    val caption = row.valueOrEmpty("body").ifBlank {
        if (asset) row.valueOrEmpty("title").trim().takeUnless(fileTitle::matches).orEmpty() else ""
    }
    val duration = (row.optLong("durationMs") / 1000).toInt()
    val title = caption.take(300).ifBlank { creator }
    val reference = MobsterCommunityMedia.reference(id, asset)
    val public = row.optString("publicationState", "published") == "published" &&
        row.optString("moderationState", "approved") == "approved" && row.optString("visibility", "public") == "public"
    /** Send only actual feed exposures through their original account-bound session. */
    suspend fun reportStaticView(owner:String,surface:String,seconds:Long,position:Int) {
        val token=exposureToken ?: return
        if(owner!=exposureOwner || MobsterSession.accountId.value!=owner || !public ||
            kind !in setOf("image","text") || surface !in setOf("home","shorts") || seconds !in 1L..20L) return
        val event=JSONObject().put("eventId",UUID.randomUUID().toString()).put("contentId",id)
            .put("eventType",kind+"_view_duration").put("occurredAt",Instant.now().toString())
            .put("activeDurationMs",seconds*1000L).put("surface",surface).put("position",position.coerceIn(0,10000))
        try {
            MobsterSession.authenticated("POST","/feed/events",
                JSONObject().put("events",org.json.JSONArray().put(event)),expectedId=owner,feedSession=token)
        } catch(cancelled:CancellationException) { throw cancelled }
        catch(_:Exception) { /* Local evidence remains available; never retry under a different session. */ }
    }
    val images = buildList {
        add(id to asset)
        val gallery = row.optJSONArray("attachmentContentIds")
        if (!asset && gallery != null) for (index in 1 until minOf(10, gallery.length()))
            add(UUID.fromString(gallery.getString(index)).toString() to true)
    }
}

internal data class NativePage(val posts: List<NativePost>, val token: String, val cursor: String?)

internal suspend fun nativePage(owner: String, surface: String, previous: NativePage? = null): NativePage {
    val path = "/feed?surface=$surface&limit=6" +
        (previous?.cursor?.let { "&cursor=" + Uri.encode(it) } ?: "")
    val data = MobsterSession.authenticated("GET", path, expectedId = owner, feedSession = previous?.token)
    check(MobsterSession.accountId.value == owner)
    val token=data.getString("feedSessionToken")
    require(token.length in 20..256)
    val items = data.getJSONArray("items")
    val posts = (0 until items.length()).mapNotNull {
        runCatching { NativePost(items.getJSONObject(it),owner,token) }.getOrNull()
    }.filter { it.public && it.kind in setOf("text", "image", "audio", "video") }
    return NativePage(posts, token,
        data.valueOrEmpty("nextCursor").takeUnless { it.isBlank() || it == previous?.cursor })
}

@Composable
private fun PostGallery(owner: String, post: NativePost, immersive: Boolean = false, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    NativeCarousel(post.images.size,modifier=modifier,immersive=immersive) { index, onRatio ->
        val (id, asset) = post.images[index]
        var url by remember(owner, id) { mutableStateOf<String?>(null) }
        var failed by remember(owner, id) { mutableStateOf(false) }
        var attempt by remember(owner, id) { mutableIntStateOf(0) }
        LaunchedEffect(owner, id, attempt) {
            failed = false
            url = null
            try {
                val grant = MobsterCommunityMedia.grant(owner, id, asset)
                check(grant.getString("mediaType") == "image")
                url = grant.getString("url")
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { failed = true }
        }
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            when {
                failed -> TextButton(onClick = { attempt++ }) { Text("Retry image") }
                url == null -> CircularProgressIndicator(Modifier.size(24.dp))
                else -> AsyncImage(model = ImageRequest.Builder(context).data(url)
                    .diskCachePolicy(CachePolicy.DISABLED).memoryCachePolicy(CachePolicy.DISABLED)
                    .build(),
                    contentDescription = "Image ${index + 1} of ${post.images.size}",
                    modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Fit,
                    onSuccess = { state ->
                        val image = state.result.drawable
                        if (image.intrinsicWidth > 0 && image.intrinsicHeight > 0)
                            onRatio(image.intrinsicWidth.toFloat() / image.intrinsicHeight)
                    }, onError = { if (attempt == 0) attempt++ else failed = true })
            }
        }
    }
}

@Composable
internal fun NativeCarousel(count: Int, modifier:Modifier=Modifier, immersive:Boolean=false,
                            page: @Composable (Int, (Float) -> Unit) -> Unit) {
    val pager = rememberPagerState { count }
    val ratios = remember(count) { mutableStateMapOf<Int, Float>() }
    val ratio = ratios[pager.settledPage] ?: ratios[0] ?: 1f
    Column(modifier.fillMaxWidth()) {
    Box(if (immersive) Modifier.weight(1f).fillMaxWidth() else Modifier.fillMaxWidth().animateContentSize()) {
        HorizontalPager(state = pager, modifier = if (immersive) Modifier.fillMaxSize() else Modifier.fillMaxWidth().aspectRatio(ratio),
            beyondViewportPageCount = if (!immersive && count > 1) 1 else 0) { index ->
            page(index) { ratios[index] = it.coerceIn(.2f, 5f) }
        }
        if (count > 1) Text("${pager.currentPage + 1}/${count}",
            Modifier.align(Alignment.TopEnd).padding(10.dp).background(Color.Black.copy(alpha = .7f), CircleShape)
                .padding(horizontal = 10.dp, vertical = 4.dp),
            color = Color.White, style = MaterialTheme.typography.labelMedium)
    }
    if (count > 1) Row(Modifier.fillMaxWidth().padding(top = 9.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp, Alignment.CenterHorizontally)) {
        repeat(count) { index ->
            Spacer(Modifier.size(7.dp).background(MaterialTheme.colorScheme.onSurface
                .copy(alpha = if (index == pager.currentPage) 1f else .3f), CircleShape))
        }
    }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun NativePostCard(owner: String, post: NativePost, onAuthor: (() -> Unit)? = null,
                           onFollow: (() -> Unit)? = null, onWithdraw: (() -> Unit)? = null,
                           videoCard: (@Composable (@Composable () -> Unit, () -> Unit) -> Unit)? = null,
                           immersiveImage:Boolean=false,
                           recommendationSurface:String="home",
                           socialLayout: Boolean = false,
                           onHide: (Boolean) -> Unit) {
    val context = LocalContext.current
    val authorAction: (() -> Unit)? = onAuthor ?: if (post.public && mobsterProfileId(post.creatorId) != null) {
        { openMobsterPublicProfile(context, owner, post.creatorId) }
    } else null
    val scope = rememberCoroutineScope()
    var comments by remember { mutableStateOf(false) }
    var menu by remember { mutableStateOf(false) }
    var report by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var liked by remember(owner, post.row) { mutableStateOf(post.row.optBoolean("liked")) }
    var disliked by remember(owner, post.row) { mutableStateOf(post.row.optBoolean("disliked")) }
    var count by remember(owner, post.row) { mutableLongStateOf(post.row.optLong("likeCount")) }
    var commentCount by remember(owner, post.row) { mutableStateOf<Long?>(null) }
    fun applyReaction(result: JSONObject) {
        liked = result.getBoolean("liked")
        disliked = result.getBoolean("disliked")
        count = result.getLong("likeCount")
        post.row.put("liked", liked).put("disliked", disliked).put("likeCount", count)
    }
    val reactionScope = remember(post.id) { MobsterRealtimeScope("reactions",post.id) }
    MobsterRealtimeLease(owner,reactionScope,enabled=post.public)
    val realtime by MobsterRealtime.view.collectAsState()
    val reactionSnapshot = realtime.snapshots.entries.firstOrNull {
        it.key.kind=="reactions" && post.id in it.key.ids
    }?.value.takeIf { realtime.owner==owner && realtime.online }
    LaunchedEffect(owner,post.id,reactionSnapshot) {
        if (busy || reactionSnapshot.isNullOrEmpty() || MobsterSession.accountId.value!=owner) return@LaunchedEffect
        val items=runCatching {
            val array=JSONObject(reactionSnapshot).getJSONArray("items")
            List(array.length()) { array.getJSONObject(it) }
        }.getOrNull() ?: return@LaunchedEffect
        val result=items.firstOrNull { it.optString("postId")==post.id }
        if (result==null) {
            onHide(false)
            return@LaunchedEffect
        }
        applyReaction(result)
        commentCount=result.optLong("commentCount").coerceAtLeast(0L)
    }
    val playable = post.kind == "video" || post.kind == "audio"
    if (playable) LaunchedEffect(owner, post.row) {
        MobsterNativeLibrary.postReactions.collect { (viewer, result) ->
            if (viewer == owner && result.optString("postId") == post.id) applyReaction(result)
        }
    }
    fun react(action: String) {
        if (busy) return
        busy = true
        scope.launch {
            try {
                val body = JSONObject().put("postId", post.id)
                if (action == "not_interested") body.put("notInterested", true) else body.put("reaction", action)
                val libraryVote = playable && action != "not_interested"
                val result = if (libraryVote) MobsterNativeLibrary.reactToPost(owner, post, action, disliked)
                    else MobsterSession.authenticated("POST", "/community/likes", body, expectedId = owner)
                check(result.getString("postId") == post.id && MobsterSession.accountId.value == owner)
                if (!libraryVote) FeedEngagement.record(context, if (action == "none") (if (liked) "unlike" else "undislike") else action,
                    post.reference, post.title, post.creator, "Mobster",surface=recommendationSurface,mediaType=post.kind)
                if (action == "not_interested") onHide(false) else applyReaction(result)
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { Toast.makeText(context, "Could not save feedback. Try again.", Toast.LENGTH_SHORT).show() }
            finally { busy = false }
        }
    }
    fun play() {
        if (MobsterSession.accountId.value != owner) return
        val audio = post.kind == "audio"
        val intent = if (audio) Intent(context, MobsterAudioPlayerActivity::class.java) else Intent(VideoRequest.ACTION)
        launchMobsterAudioOrActivity(context, intent
            .putExtra(VideoRequest.EXTRA_PLAYER_URL, post.reference)
            .putExtra(VideoRequest.EXTRA_PLAYER_TITLE, post.title)
            .putExtra(VideoRequest.EXTRA_PLAYER_UPLOADER, post.creator)
            .putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, "Mobster")
            .putExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_ID, post.creatorId)
            .putExtra(MobsterAudioPlayerActivity.EXTRA_ARTIST, post.creator)
            .putExtra(MobsterAudioPlayerActivity.EXTRA_CREATOR_ID, post.creatorId)
            .putExtra(VideoRequest.EXTRA_PLAYER_SURFACE, if (audio) "music" else "home"))
    }
    if (comments) ModalBottomSheet(onDismissRequest = { comments = false },
        containerColor = MaterialTheme.colorScheme.background,
        contentColor = MaterialTheme.colorScheme.onSurface,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = false)) {
        MobsterNativeCommentScreen(owner, post.id) { comments = false }
    }
    if (report) MobsterReportDialog(owner, post.id, null) { report = false }
    fun shareOutside() {
        val link = BuildConfig.MOBSTER_ACCOUNT_API_URL.trimEnd('/') + "/post/" + post.id
        val text = listOf(post.creator, post.caption, link).filter { it.isNotBlank() }.joinToString("\n")
        context.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND)
            .setType("text/plain").putExtra(Intent.EXTRA_TEXT, text), "Share post"))
    }
    var shareSheet by remember(owner,post.id) { mutableStateOf(false) }
    var shareHandle by remember(owner,post.id) { mutableStateOf("") }
    var shareError by remember(owner,post.id) { mutableStateOf("") }
    var sendingShare by remember(owner,post.id) { mutableStateOf(false) }
    fun sharePost() { if(post.public) shareSheet=true else shareOutside() }
    if(shareSheet) ModalBottomSheet(onDismissRequest={ if(!sendingShare) shareSheet=false },
        containerColor=MaterialTheme.colorScheme.background) {
        Column(Modifier.fillMaxWidth().padding(16.dp),verticalArrangement=Arrangement.spacedBy(12.dp)) {
            Text("Share",style=MaterialTheme.typography.titleLarge)
            Text("Send privately to someone who follows you on Mobster.",style=MaterialTheme.typography.bodyMedium)
            OutlinedTextField(value=shareHandle,onValueChange={ shareHandle=it.take(33); shareError="" },
                label={Text("Username")},singleLine=true,modifier=Modifier.fillMaxWidth(),enabled=!sendingShare)
            if(shareError.isNotBlank()) Text(shareError,color=MaterialTheme.colorScheme.error)
            Button(onClick={
                if(MobsterSession.accountId.value!=owner) return@Button
                sendingShare=true
                scope.launch {
                    try {
                        val result=MobsterSession.authenticated("POST","/community/shares",
                            JSONObject().put("postId",post.id).put("username",shareHandle.trim().removePrefix("@")),expectedId=owner)
                        check(result.optBoolean("accepted"))
                        if(MobsterSession.accountId.value==owner) {
                            shareSheet=false; shareHandle=""
                            Toast.makeText(context,"Shared on Mobster",Toast.LENGTH_SHORT).show()
                        }
                    } catch(cancelled:CancellationException) { throw cancelled }
                    catch(_:Exception) { shareError="Could not share. Check the username and follower relationship." }
                    finally { sendingShare=false }
                }
            },enabled=!sendingShare && shareHandle.trim().removePrefix("@").matches(Regex("[A-Za-z0-9_]{3,32}")),
                modifier=Modifier.fillMaxWidth()) { Text(if(sendingShare) "Sharing…" else "Send on Mobster") }
            TextButton(onClick={shareSheet=false;shareOutside()},enabled=!sendingShare) { Text("Share outside Mobster") }
        }
    }
    val overflow: @Composable () -> Unit = {
        Box {
            IconButton(onClick = { menu = true }) { Icon(Icons.Outlined.MoreHoriz, "More actions") }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                if (post.public) {
                    DropdownMenuItem(text = { Text(if (disliked) "Undo dislike" else "Dislike") },
                        leadingIcon = { Icon(if (disliked) Icons.Filled.ThumbDown else Icons.Outlined.ThumbDown, null) },
                        enabled = !busy, onClick = { menu = false; react(if (disliked) "none" else "dislike") })
                    if (post.creatorId == owner && post.kind in setOf("image", "video", "audio")) {
                        val downloadReferences = if (post.kind == "image") post.images.map { (id, asset) ->
                            MobsterCommunityMedia.reference(id, asset)
                        } else listOf(post.reference)
                        downloadReferences.forEachIndexed { index, reference ->
                            DropdownMenuItem(
                                text = { Text(if (downloadReferences.size > 1) "Download image ${index + 1}" else "Download original") },
                                leadingIcon = { Icon(Icons.Outlined.Download, null) },
                                onClick = {
                                    menu = false
                                    scope.launch {
                                        NativeMusicDownload.enqueueWithFeedback(context,
                                            PlayerQueueItem(reference, post.title), owner)
                                    }
                                })
                        }
                    }

                    if (post.creatorId != owner) {
                        DropdownMenuItem(text = { Text("Report") },
                            leadingIcon = { Icon(Icons.Outlined.Flag, null) }, onClick = { menu = false; report = true })
                        DropdownMenuItem(text = { Text("Not interested") },
                            leadingIcon = { Icon(Icons.Outlined.Block, null) }, enabled = !busy,
                            onClick = { menu = false; react("not_interested") })
                        DropdownMenuItem(text = { Text("Don’t recommend this creator") },
                            leadingIcon = { Icon(Icons.Outlined.PersonRemove, null) }, onClick = {
                            menu = false
                            FeedEngagement.hideCreator(context, "Mobster", post.creator, post.creatorId)
                            onHide(true)
                        })
                    }
                }
                if (onFollow != null) DropdownMenuItem(text = {
                    Text(if (post.row.optBoolean("following")) "Unfollow" else "Follow")
                }, onClick = { menu = false; onFollow() })
                if (onWithdraw != null) DropdownMenuItem(text = { Text("Withdraw post") },
                    onClick = { menu = false; onWithdraw() })
            }
        }
    }
    val libraryRevision by MobsterNativeLibrary.changes.collectAsState()
    val signedInOwner by MobsterSession.accountId.collectAsState()
    var confirmedSaved by remember(owner, post.reference) { mutableStateOf<Boolean?>(null) }
    if (playable && post.public) LaunchedEffect(owner, post.reference, signedInOwner, libraryRevision) {
        if (signedInOwner != owner) { confirmedSaved = null; return@LaunchedEffect }
        try {
            val state = MobsterNativeLibrary.reactionState(owner, post.reference)
            if (MobsterSession.accountId.value == owner) confirmedSaved = state.saved
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { /* Keep the last confirmed action, not a fake selected state. */ }
    }
    val saved = confirmedSaved == true
    val identity: @Composable (Modifier, Boolean) -> Unit = { modifier, mediaTitle ->
        Row(modifier, verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Box(Modifier.size(36.dp).clickable(enabled = authorAction != null) { authorAction?.invoke() }) {
                MobsterProfileAvatar(owner, post.row.valueOrEmpty("avatarAssetId").ifBlank { null })
            }
            Column(Modifier.weight(1f)) {
                if (mediaTitle && post.caption.isNotBlank()) {
                    Text(post.title, maxLines = 2, overflow = TextOverflow.Ellipsis,
                        style = MaterialTheme.typography.titleLarge.copy(fontSize = 20.sp),
                        fontWeight = androidx.compose.ui.text.font.FontWeight.Medium)
                }
                val time = relativePostTime(post.row.optString("createdAt", post.row.optString("publishedAt")))
                Text(listOf(post.creator, time).filter { it.isNotBlank() }.joinToString(" · "),
                    modifier = Modifier.clickable(enabled = authorAction != null) { authorAction?.invoke() },
                    maxLines = 1, overflow = TextOverflow.Ellipsis,
                    style = if (mediaTitle && post.caption.isNotBlank()) MaterialTheme.typography.bodySmall.copy(fontSize = 13.sp)
                        else MaterialTheme.typography.titleMedium,
                    color = if (mediaTitle && post.caption.isNotBlank()) MaterialTheme.colorScheme.onSurfaceVariant
                        else MaterialTheme.colorScheme.onBackground)
            }
            overflow()
        }
    }
    val mediaTitle = playable && !socialLayout
    val header: @Composable () -> Unit = {
        Column(Modifier.fillMaxWidth().padding(start = 16.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp)) {
            identity(Modifier.fillMaxWidth(), mediaTitle)
            if (!mediaTitle && post.caption.isNotBlank()) Text(post.caption,
                modifier = Modifier.padding(end = 8.dp),
                style = MaterialTheme.typography.bodyLarge,
                maxLines = if (immersiveImage) 4 else Int.MAX_VALUE, overflow = TextOverflow.Ellipsis)
        }
    }
    val footer: @Composable () -> Unit = {
        Column(Modifier.fillMaxWidth()) {
            if (mediaTitle && post.kind == "video") header()
            if (post.public) Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween) {
                MobsterFeedAction(if (liked) Icons.Filled.ThumbUp else Icons.Outlined.ThumbUp,
                    if (liked) "Unlike" else "Like", { react(if (liked) "none" else "like") },
                    label = count.takeIf { it > 0 }?.toString(), selected = liked, enabled = !busy)
                MobsterFeedAction(Icons.Outlined.ChatBubbleOutline, "Comments", { comments = true },
                    label = commentCount?.takeIf { it > 0 }?.toString())
                MobsterFeedAction(Icons.Outlined.Share, "Share", ::sharePost, label = "Share")
                if (playable) {
                    MobsterFeedAction(if (saved) Icons.Filled.Bookmark else Icons.Outlined.BookmarkBorder,
                        if (saved) "Remove from saved" else "Save", {
                            MobsterNativeLibrary.requestReaction(context, owner, "saved",
                                WatchHistoryEntry(post.reference, post.title, uploader = post.creator, platform = "Mobster"))
                        }, selected = saved, enabled = signedInOwner == owner)
                }
            }
            if (!post.public) Text(post.row.optString("moderationState"), Modifier.padding(16.dp),
                style = MaterialTheme.typography.labelSmall)
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = .45f),
                modifier = Modifier.padding(horizontal = 16.dp))
        }
    }
    Surface(modifier=if(immersiveImage) Modifier.fillMaxSize() else Modifier,
        color = MaterialTheme.colorScheme.background,
        shape = RoundedCornerShape(0.dp)) {
        Column(if(immersiveImage) Modifier.fillMaxSize().statusBarsPadding().padding(top=56.dp).navigationBarsPadding() else Modifier) {
            // Text and image posts identify the creator and caption before the media.
            // Video feed titles sit immediately below the player, separate from actions.
            if (!mediaTitle || post.kind != "video" || !post.public) header()
            if (post.public && post.kind == "video") {
                val like = { if (!liked) react("like") }
                if (videoCard != null) videoCard(footer, like)
                else NativeFeedVideo(post, ::play, like, footer)
            } else {
                if (post.public && post.kind == "image") PostGallery(owner, post,immersiveImage,
                    if(immersiveImage) Modifier.weight(1f) else Modifier)
                if (post.public && post.kind == "audio") FilledTonalButton(onClick = ::play,
                    modifier = Modifier.padding(start = 14.dp, top = 10.dp)) {
                    Icon(Icons.Outlined.PlayArrow, null)
                    Text("Play audio")
                }
                footer()
            }
        }
    }
}

/** Preserve order within each ranked lane. */
internal fun <T, U> mixNativeRows(external: List<T>, native: List<U>): List<Pair<T?, U?>> = buildList {
    var next = 0
    external.forEachIndexed { index, row ->
        add(row to null)
        if (index % 3 == 0 && next < native.size) add(null to native[next++])
    }
    while (next < native.size) add(null to native[next++])
}
