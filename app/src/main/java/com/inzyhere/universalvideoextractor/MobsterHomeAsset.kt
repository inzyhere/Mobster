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
        containerColor = MaterialTheme.colorScheme.surface.copy(alpha = .96f),
        contentColor = MaterialTheme.colorScheme.onSurface,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = false)) {
        MobsterNativeCommentScreen(owner, post.id) { comments = false }
    }
    if (report) MobsterReportDialog(owner, post.id, null) { report = false }
    val identity: @Composable (Modifier) -> Unit = { modifier ->
        Row(modifier.clickable(enabled = onAuthor != null) { onAuthor?.invoke() },
            verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(38.dp)) {
                MobsterProfileAvatar(owner, post.row.valueOrEmpty("avatarAssetId").ifBlank { null })
            }
            Column(Modifier.padding(start = MobsterSpacing.xs)) {
                Text(post.creator, maxLines = 1, overflow = TextOverflow.Ellipsis,
                    style = MaterialTheme.typography.titleSmall)
                val time = relativePostTime(post.row.optString("createdAt", post.row.optString("publishedAt")))
                Text(listOf(when (count) { 0L -> ""; 1L -> "1 like"; else -> "$count likes" }, time)
                    .filter { it.isNotBlank() }.joinToString(" · "),
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
    val footer: @Composable () -> Unit = {
        Column(Modifier.fillMaxWidth().padding(start = 14.dp, end = 4.dp, top = 10.dp, bottom = 8.dp)) {
            if (!socialLayout && post.caption.isNotBlank()) Text(post.caption, Modifier.padding(end = 10.dp, bottom = 6.dp),
                style = if (post.kind == "text") MaterialTheme.typography.bodyLarge else MaterialTheme.typography.titleSmall,
                maxLines = if (immersiveImage) 4 else Int.MAX_VALUE, overflow = TextOverflow.Ellipsis)
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                if (!socialLayout) identity(Modifier.weight(1f))
                if (post.public) {
                    IconButton(enabled = !busy, onClick = { react(if (liked) "none" else "like") }) {
                        Icon(if (liked) Icons.Filled.ThumbUp else Icons.Outlined.ThumbUp, if (liked) "Unlike" else "Like")
                    }
                    IconButton(enabled = !busy, onClick = { react(if (disliked) "none" else "dislike") }) {
                        Icon(if (disliked) Icons.Filled.ThumbDown else Icons.Outlined.ThumbDown, if (disliked) "Undo dislike" else "Dislike")
                    }
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        IconButton(onClick = { comments = true }) { Icon(Icons.Outlined.ChatBubbleOutline, "Comments") }
                        commentCount?.takeIf { it>0 }?.let { Text(it.toString(),style=MaterialTheme.typography.labelSmall) }
                    }
                }
                if (socialLayout) Spacer(Modifier.weight(1f))
                Box {
                    IconButton(onClick = { menu = true }) { Icon(Icons.Outlined.MoreHoriz, "More actions") }
                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                        if (post.public) {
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
                            DropdownMenuItem(text = { Text("Share") },
                                leadingIcon = { Icon(Icons.Outlined.Share, null) }, onClick = {
                                menu = false
                                val link = BuildConfig.MOBSTER_ACCOUNT_API_URL.trimEnd('/') + "/post/" + post.id
                                val text = listOf(post.creator, post.caption, link).filter { it.isNotBlank() }.joinToString("\n")
                                context.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND)
                                    .setType("text/plain").putExtra(Intent.EXTRA_TEXT, text), "Share post"))
                            })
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
            if (!post.public) Text(post.row.optString("moderationState"), style = MaterialTheme.typography.labelSmall)
        }
    }
    Surface(modifier=if(immersiveImage) Modifier.fillMaxSize() else Modifier,
        color = MaterialTheme.colorScheme.surfaceContainer,
        shape = RoundedCornerShape(bottomStart = MobsterCorners.card, bottomEnd = MobsterCorners.card)) {
        Column(if(immersiveImage) Modifier.fillMaxSize().statusBarsPadding().padding(top=56.dp).navigationBarsPadding() else Modifier) {
            if (socialLayout) {
                Column(Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.xs),
                    verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                    identity(Modifier.fillMaxWidth().heightIn(min = MobsterTouchTarget.minimum))
                    if (post.caption.isNotBlank()) Text(post.caption, style = MaterialTheme.typography.bodyLarge)
                }
            }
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
