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
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.material.icons.filled.Bookmark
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
    // The server classifies uploaded media; do not route a mixed post or long video to Shorts.
    val isKnownShort: Boolean get() = kind == "video" && !carousel &&
        MobsterMediaSurfacePolicy.nativeShort(row.optLong("durationMs"), row.opt("isShort") == true,
            row.optInt("width"), row.optInt("height"))
    val creatorId = row.optString("authorId", row.optString("creatorId"))
    val creator = row.valueOrEmpty("username").takeIf { it.isNotBlank() && !it.startsWith("m_") }?.let { "@$it" }
        ?: row.valueOrEmpty("displayName").ifBlank { row.valueOrEmpty("creatorName") }
            .takeUnless { it.isBlank() || it.startsWith("m_") } ?: "Mobster member"
    val caption get() = row.valueOrEmpty("body").ifBlank {
        if (asset) row.valueOrEmpty("title").trim().takeUnless(fileTitle::matches).orEmpty() else ""
    }
    val duration = (row.optLong("durationMs") / 1000).toInt()
    val title get() = caption.take(300).ifBlank { creator }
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
    val pages: List<PostAttachment> = run {
        val ids = row.optJSONArray("attachmentContentIds")
        val types = row.optJSONArray("attachmentMediaTypes")
        if (asset || ids == null || ids.length() == 0) listOf(PostAttachment(id, kind))
        else {
            require(ids.length() <= 10 && (types == null || types.length() == ids.length()))
            List(ids.length()) { index ->
                val type = types?.getString(index) ?: if (index == 0) kind else "image"
                PostAttachment(UUID.fromString(ids.getString(index)).toString(), type)
            }.also { pages ->
                require(pages.first().kind == kind)
                MobsterPostMediaPolicy.validateSubmission("", pages.map { it.kind }, pages.map { it.key })
            }
        }
    }
    val carousel = pages.size > 1

}

internal data class NativePage(val posts: List<NativePost>, val token: String, val cursor: String?)

internal suspend fun nativePage(owner: String, surface: String, previous: NativePage? = null): NativePage {
    val path = "/feed?surface=$surface&limit=6" +
        (previous?.cursor?.let { "&cursor=" + Uri.encode(it) } ?: "")
    val data = MobsterSession.authenticated("GET", path, expectedId = owner,
        feedSession = previous?.token, metadataOnlyFeed = true)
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
    key(owner, post.id) {
        val pager = rememberPagerState { post.pages.size }
        NativeCarousel(post.pages.size, modifier, immersive, pager) { index, onRatio ->
            PostMediaPage(owner, post.pages[index], index, post.pages.size,
                active = pager.settledPage == index && !pager.isScrollInProgress,
                parent = post.id.takeUnless { post.asset }, onRatio = onRatio)
        }
    }
}

@Composable
internal fun NativeCarousel(count: Int, modifier:Modifier=Modifier, immersive:Boolean=false,
                            pager: androidx.compose.foundation.pager.PagerState = rememberPagerState { count },
                            page: @Composable (Int, (Float) -> Unit) -> Unit) {
    val ratios = remember(count) { mutableStateMapOf<Int, Float>() }
    val ratio = if (count > 1) 1f else ratios[0] ?: 1f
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
    var visualDownloadAsset by remember(owner, post.id) { mutableStateOf<String?>(null) }
    var report by remember { mutableStateOf(false) }
    val reactionGeneration = MobsterSession.sessionGeneration.collectAsState().value
    var busy by remember(owner,post.id,reactionGeneration) { mutableStateOf(false) }
    var pendingReaction by remember(owner,post.id,reactionGeneration) { mutableStateOf<String?>(null) }
    var liked by remember(owner, post.row,reactionGeneration) { mutableStateOf(post.row.optBoolean("liked")) }
    var disliked by remember(owner, post.row,reactionGeneration) { mutableStateOf(post.row.optBoolean("disliked")) }
    var count by remember(owner, post.row,reactionGeneration) {
        mutableStateOf(post.row.optLong("likeCount").takeIf { post.row.has("likeCount") && !post.row.isNull("likeCount") })
    }
    var commentCount by remember(owner, post.row) {
        mutableStateOf(post.row.optLong("commentCount").takeIf { post.row.has("commentCount") && !post.row.isNull("commentCount") })
    }
    val reactionDisplay = MobsterReactionProjection(liked,disliked,count).withIntent(pendingReaction)
    fun currentReactionSession() = MobsterSession.accountId.value==owner &&
        MobsterSession.sessionGeneration.value==reactionGeneration
    fun applyReaction(result: JSONObject) {
        if (!currentReactionSession()) return
        val nextLiked = result.opt("liked") as? Boolean ?: return
        val nextDisliked = result.opt("disliked") as? Boolean ?: return
        val nextCount = result.optLong("likeCount",-1).takeIf { it>=0 } ?: return
        if (nextLiked && nextDisliked) return
        liked = nextLiked
        disliked = nextDisliked
        count = nextCount
        post.row.put("liked", liked).put("disliked", disliked).put("likeCount", count)
    }
    val reactionScope = remember(post.id) { MobsterRealtimeScope("reactions",post.id) }
    MobsterRealtimeLease(owner,reactionScope,enabled=post.public)
    val realtime = MobsterRealtime.view.collectAsState().value
    val liveSnapshot = realtime.snapshots.entries.firstOrNull {
        it.key.kind=="reactions" && post.id in it.key.ids
    }?.value.takeIf { realtime.matchesCurrent(owner) && realtime.online }
    val reactionSnapshot = liveSnapshot ?: realtime.fallbackSnapshots.entries.firstOrNull {
        it.key.kind=="reactions" && post.id in it.key.ids
    }?.value.takeIf { realtime.matchesCurrent(owner) }
    LaunchedEffect(owner,post.id,reactionGeneration,reactionSnapshot) {
        if (busy || reactionSnapshot.isNullOrEmpty() || !currentReactionSession() || !realtime.matchesCurrent(owner)) return@LaunchedEffect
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
        if (result.has("commentCount")) {
            commentCount=result.getLong("commentCount").coerceAtLeast(0L)
            post.row.put("commentCount",commentCount)
        }
    }
    val playable = !post.carousel && post.kind in setOf("video","audio")
    val canSave = playable || post.carousel
    var editing by remember(owner, post.id) { mutableStateOf(false) }
    var deleting by remember(owner, post.id) { mutableStateOf(false) }
    if (deleting && post.creatorId == owner) {
        MobsterOwnerDeleteDialog(owner, MobsterOwnerDeleteTarget(post.id, post.asset),
            onDismiss = { deleting = false }, onDeleted = { onHide(false) })
    }
    var caption by remember(owner, post.row) { mutableStateOf(post.caption) }
    if (editing) {
        var text by androidx.compose.runtime.saveable.rememberSaveable(owner, post.id) { mutableStateOf(caption) }
        AlertDialog(onDismissRequest = { if (!busy) editing = false }, title = { Text("Edit caption") },
            text = { MobsterEntityOutlinedField(text, { text = it }, owner=owner, maxLength=10000, enabled = !busy,
                label = { Text("Caption") }, maxLines = 6) },
            dismissButton = { TextButton(enabled = !busy, onClick = { editing = false }) { Text("Cancel") } },
            confirmButton = { TextButton(enabled = !busy, onClick = {
                busy = true
                scope.launch {
                    try {
                        val result = MobsterSession.authenticated("POST", "/me/posts/edit",
                            JSONObject().put("postId", post.id).put("body", text), expectedId = owner)
                        check(result.getString("postId") == post.id && MobsterSession.accountId.value == owner)
                        caption = result.getString("body")
                        post.row.put("body", caption)
                        editing = false
                        MobsterHomePublication.published()
                    } catch (cancelled: CancellationException) { throw cancelled }
                    catch (_: Exception) { Toast.makeText(context,"Could not save caption.", Toast.LENGTH_SHORT).show() }
                    finally { busy = false }
                }
            }) { Text("Save") } })
    }
    if (playable) LaunchedEffect(owner, post.row,reactionGeneration) {
        MobsterNativeLibrary.postReactions.collect { (viewer,stamp,result) ->
            if (viewer == owner && stamp==reactionGeneration && currentReactionSession() && result.optString("postId") == post.id) applyReaction(result)
        }
    }
    LaunchedEffect(owner,post.id,reactionGeneration) {
        MobsterSocialOutbox.acknowledgements.collect { ack ->
            if(ack.owner==owner && ack.generation==reactionGeneration && currentReactionSession() &&
                ack.route=="/community/likes" && ack.target==post.id) {
                if(ack.result.optBoolean("notInterested")) onHide(false) else applyReaction(ack.result)
            }
        }
    }
    fun react(action: String) {
        if (busy || !currentReactionSession()) return
        val previouslyLiked = liked
        val previouslyDisliked = disliked
        busy = true
        pendingReaction = action.takeIf { it in setOf("like","dislike","none") }
        scope.launch {
            try {
                if (!currentReactionSession()) return@launch
                val body = JSONObject().put("postId", post.id)
                if (action == "not_interested") body.put("notInterested", true) else body.put("reaction", action)
                val libraryVote = playable && action != "not_interested"
                val result = if (libraryVote) when(val submission=MobsterNativeLibrary.reactToPost(owner,post,action,previouslyDisliked,reactionGeneration)) {
                    is MobsterNativeLibrary.PostReactionSubmission.Confirmed -> submission.result
                    MobsterNativeLibrary.PostReactionSubmission.Queued -> {
                        if(currentReactionSession()) Toast.makeText(context,"Feedback queued.",Toast.LENGTH_SHORT).show()
                        return@launch
                    }
                } else when(val queued=MobsterSocialOutbox.submit(owner,"/community/likes",body,guard={currentReactionSession()})) {
                        is MobsterSocialOutbox.Submission.Committed -> queued.response
                        MobsterSocialOutbox.Submission.Queued -> {
                            if(currentReactionSession()) Toast.makeText(context,"Feedback queued.",Toast.LENGTH_SHORT).show()
                            return@launch
                        }
                    }
                if (!currentReactionSession()) return@launch
                check(result.getString("postId") == post.id)
                if (!libraryVote) FeedEngagement.record(context, if (action == "none") (if (previouslyLiked) "unlike" else "undislike") else action,
                    post.reference, post.title, post.creator, "Mobster",surface=recommendationSurface,mediaType=post.kind)
                if (action == "not_interested") onHide(false) else applyReaction(result)
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) {
                if(currentReactionSession()) Toast.makeText(context, "Could not save feedback. Try again.", Toast.LENGTH_SHORT).show()
            }
            // Queued is not committed. Drop only the in-flight display intent;
            // preserve the last confirmed row and any newer authoritative receipt.
            finally { pendingReaction = null; busy = false }
        }
    }
    fun play() {
        if (MobsterSession.accountId.value != owner) return
        val audio = post.kind == "audio"
        // Native cards carry an authoritative server-side short flag.
        if (post.isKnownShort) {
            launchSingleShort(context, post.reference, post.title, post.creator, "Mobster",
                duration = post.duration, channelId = post.creatorId)
            return
        }
        val intent = if (audio) Intent(context, MobsterAudioPlayerActivity::class.java) else Intent(VideoRequest.ACTION)
        launchMobsterAudioOrActivity(context, intent
            .putExtra(VideoRequest.EXTRA_PLAYER_URL, post.reference)
            .putExtra(VideoRequest.EXTRA_PLAYER_TITLE, post.title)
            .putExtra(VideoRequest.EXTRA_PLAYER_DESCRIPTION, post.caption)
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
        MobsterNativeCommentScreen(owner, post.id, onCount = { commentCount = it; post.row.put("commentCount",it) }) { comments = false }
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
    visualDownloadAsset?.let { id ->
        VisualDownloadPermissionDialog(owner, id) { visualDownloadAsset = null }
    }
    val overflow: @Composable () -> Unit = {
        Box {
            IconButton(onClick = { menu = true }) { Icon(Icons.Outlined.MoreHoriz, "More actions") }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                if (post.public) {
                    DropdownMenuItem(text = { Text(if (reactionDisplay.disliked) "Undo dislike" else "Dislike") },
                        leadingIcon = { Icon(if (reactionDisplay.disliked) Icons.Filled.ThumbDown else Icons.Outlined.ThumbDown, null) },
                        enabled = !busy, onClick = { menu = false; react(if (disliked) "none" else "dislike") })
                    if (post.creatorId == owner && !post.asset && post.kind in setOf("image", "video", "audio")) {
                        DropdownMenuItem(text = { Text("Edit caption") },
                            onClick = { menu = false; editing = true })
                    }
                    post.pages.forEachIndexed { index, item ->
                        val visual = item.kind in setOf("image", "video")
                        val owns = post.creatorId == owner
                        if (visual || (owns && item.kind == "audio")) {
                            val reference = if (index == 0) post.reference
                                else MobsterCommunityMedia.reference(item.key, true)
                            DropdownMenuItem(
                                text = { Text(if (post.pages.size > 1) "Download item ${index + 1}" else "Download") },
                                leadingIcon = { Icon(Icons.Outlined.Download, null) },
                                onClick = {
                                    menu = false
                                    scope.launch {
                                        NativeMusicDownload.enqueueWithFeedback(context,
                                            PlayerQueueItem(reference, post.title), owner)
                                    }
                                })
                        }
                        if (visual && owns && (post.asset || item.key != post.id)) {
                            DropdownMenuItem(
                                text = { Text(if (post.pages.size > 1) "Item ${index + 1} download permission" else "Download permission") },
                                onClick = { menu = false; visualDownloadAsset = item.key })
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
                if (post.creatorId == owner || onWithdraw != null) DropdownMenuItem(
                    text = { Text("Delete", color = MaterialTheme.colorScheme.error) },
                    leadingIcon = { Icon(Icons.Outlined.DeleteOutline, null, tint = MaterialTheme.colorScheme.error) },
                    enabled = !busy && post.creatorId == owner,
                    onClick = { menu = false; if (onWithdraw != null) onWithdraw() else deleting = true })
            }
        }
    }
    val libraryRevision by MobsterNativeLibrary.changes.collectAsState()
    val signedInOwner by MobsterSession.accountId.collectAsState()
    var confirmedSaved by remember(owner, post.reference) { mutableStateOf<Boolean?>(null) }
    if (canSave && post.public) LaunchedEffect(owner, post.reference, signedInOwner, libraryRevision) {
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
                    MobsterEntityText(post.title, owner=owner, maxLines = 2, overflow = TextOverflow.Ellipsis,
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
            if (!mediaTitle && caption.isNotBlank()) MobsterEntityText(caption, owner=owner,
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
                MobsterFeedAction(if (reactionDisplay.liked) Icons.Filled.ThumbUp else Icons.Outlined.ThumbUp,
                    if (reactionDisplay.liked) "Unlike" else "Like", { react(if (liked) "none" else "like") },
                    label = reactionDisplay.count?.toString(), selected = reactionDisplay.liked, enabled = !busy)
                MobsterFeedAction(Icons.Outlined.ChatBubbleOutline, "Comments", { comments = true },
                    label = commentCount?.toString())
                MobsterFeedAction(Icons.Outlined.Share, "Share", ::sharePost, label = "Share")
                if (canSave) {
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
            if (post.public && playable && post.kind == "video") {
                val like = { if (!liked) react("like") }
                if (videoCard != null) videoCard(footer, like)
                else NativeFeedVideo(post, ::play, like, footer)
            } else {
                if (post.public && (post.carousel || post.kind == "image")) PostGallery(owner, post,immersiveImage,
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
