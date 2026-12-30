package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import java.nio.ByteBuffer
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.clickable
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.ui.Alignment
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Send
import androidx.compose.material.icons.outlined.EmojiEmotions
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.CloudUpload
import androidx.compose.material.icons.outlined.Gif
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.MoreHoriz
import androidx.compose.material.icons.outlined.FavoriteBorder
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import coil.imageLoader
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.UUID

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterNativeCommentScreen(owner: String, post: String, focusCommentId:String?=null,
                                         onCount: (Long) -> Unit = {}, onBack: () -> Unit) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val generation by MobsterSession.sessionGeneration.collectAsState()
    val commentStamp = remember(owner, generation) { MobsterSurfaceMemoryCache.Scope(owner, generation) }
    val cache = MobsterWarmSurfaceCache.memory
    val disk=remember(commentStamp,post) { MobsterDiscussionRepository(context,owner,generation,post) }
    var diskEpoch by remember(commentStamp,post) { mutableLongStateOf(0L) }
    val route = remember(post) { "discussion:$post" }
    fun currentDiscussion() = MobsterSession.accountId.value == owner &&
        MobsterSession.sessionGeneration.value == commentStamp.generation
    suspend fun invalidateDiscussion() {
        if (!currentDiscussion()) return
        diskEpoch++
        cache.invalidate(commentStamp,route)
        try { disk.clearPost() } catch(c:CancellationException) { throw c } catch(_:Exception) {}
    }
    val restored = remember(commentStamp, post) { if (currentDiscussion()) cache.read(commentStamp, route, 0)
        ?.takeIf { it.fresh }?.payload?.let(MobsterDiscussionSnapshot::decode) else null }
    var reportComment by remember(commentStamp,post) { mutableStateOf<Pair<String,JSONObject?>?>(null) }
    var rows by remember(commentStamp, post) { mutableStateOf(restored?.rows.orEmpty()) }
    var cursor by remember(commentStamp, post) { mutableStateOf(restored?.cursor) }
    var rootVerified by remember(commentStamp, post) { mutableStateOf(false) }
    var commentCount by remember(commentStamp, post) { mutableStateOf<Long?>(null) }
    val countChanged by rememberUpdatedState(onCount)
    LaunchedEffect(commentStamp, post, commentCount) {
        if (currentDiscussion()) commentCount?.let(countChanged)
    }
    var busy by remember(commentStamp, post) { mutableStateOf(true) }
    var message by remember(commentStamp, post) { mutableStateOf("") }
    var draft by remember(commentStamp, post) { mutableStateOf("") }
    var showEmoji by remember(commentStamp, post) { mutableStateOf(false) }
    var attachment by remember(commentStamp, post) { mutableStateOf<JSONObject?>(null) }
    var pickerMime by remember(commentStamp, post) { mutableStateOf<Set<String>?>(null) }
    var gifPicker by remember(commentStamp, post) { mutableStateOf(false) }
    var gifError by remember(commentStamp, post) { mutableStateOf("") }
    var gifPending by remember(commentStamp, post) { mutableStateOf<Triple<String,String,MobsterGif>?>(null) }
    val gifLoader = rememberCommentGifLoader()
    var sourceMime by remember(commentStamp, post) { mutableStateOf<Set<String>?>(null) }
    var galleryMime by remember(commentStamp, post) { mutableStateOf<Set<String>?>(null) }
    var gallery by remember(commentStamp, post) { mutableStateOf<MobsterCommentGallery.Selection?>(null) }
    var sendingGallery by remember(commentStamp, post) { mutableStateOf(false) }
    val activeOwner by MobsterSession.accountId.collectAsState()
    val imageLoader = context.applicationContext.imageLoader
    var pending by remember(commentStamp, post) { mutableStateOf<Pair<String,String>?>(null) }
    var remove by remember(commentStamp, post) { mutableStateOf<String?>(null) }

    var parent by remember(commentStamp, post) { mutableStateOf<JSONObject?>(null) }
    fun isOpenThread(row: JSONObject) = parent?.optString("commentId") == row.optString("commentId")
    var replies by remember(commentStamp, post) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var replyCursor by remember(commentStamp, post) { mutableStateOf<String?>(null) }
    var replyTarget by remember(commentStamp, post) { mutableStateOf<MobsterCommentReplyTarget?>(null) }
    val replying = replyTarget != null
    val focusRequester = remember(commentStamp, post) { FocusRequester() }
    val keyboard = LocalSoftwareKeyboardController.current
    var focusRequest by remember(commentStamp, post) { mutableIntStateOf(0) }
    var focusedRequest by remember(commentStamp, post) { mutableIntStateOf(0) }
    LaunchedEffect(focusRequest, busy, replying, activeOwner) {
        if (activeOwner == owner && !busy && replying && focusRequest != focusedRequest) {
            focusedRequest = focusRequest
            if (runCatching { focusRequester.requestFocus() }.isSuccess) keyboard?.show()
        }
    }
    fun applyCounts(result: JSONObject) {
        if (result.has("commentCount") && !result.isNull("commentCount")) {
            commentCount = result.getLong("commentCount").coerceAtLeast(0)
        }
        if (result.has("replyCount") && !result.isNull("replyCount")) parent?.let { root ->
            val id = root.getString("commentId")
            val updated = JSONObject(root.toString()).put("replyCount", result.getLong("replyCount").coerceAtLeast(0))
            parent = updated
            rows = rows.map { if (it.optString("commentId") == id) updated else it }
        }
    }
    fun selectReply(target: MobsterCommentReplyTarget) {
        replyTarget = target
        focusRequest++
    }
    val subscription=MobsterRealtimeScope("discussion",post,parentId=parent?.optString("commentId"))
    MobsterRealtimeLease(owner,subscription)
    val realtime = MobsterRealtime.view.collectAsState().value
    val pushed=realtime.snapshots[subscription].takeIf { realtime.matchesCurrent(owner) && realtime.online }
    var applied by remember(commentStamp,subscription) { mutableStateOf<String?>(null) }
    LaunchedEffect(commentStamp,subscription,pushed,busy) {
        if(busy || pushed==null || pushed==applied || !realtime.matchesCurrent(owner) || !currentDiscussion() || !rootVerified) return@LaunchedEffect
        try {
            if(pushed.isEmpty()) {
                invalidateDiscussion(); rootVerified = false
                rows=emptyList(); replies=emptyList(); cursor=null; replyCursor=null
                parent=null; replyTarget=null; commentCount=null
                message="Discussion unavailable."
            } else {
                val result=JSONObject(pushed)
                val array=result.getJSONArray("items")
                require(array.length()<=20)
                val page=List(array.length()) { array.getJSONObject(it) }
                val next=result.optString("nextCursor").takeIf { !result.isNull("nextCursor") && it.isNotBlank() }
                if(subscription.parentId!=null) { replies=page; replyCursor=next }
                else {
                    rows=page; cursor=next
                    invalidateDiscussion()
                    MobsterDiscussionSnapshot.encode(rows, cursor)?.let { payload ->
                        if (currentDiscussion()) cache.put(cache.ticket(commentStamp), route, 0, payload, refresh = true)
                    }
                }
                applyCounts(result)
                if(message=="Discussion unavailable.") message=""
            }
            applied=pushed
        } catch(_:Exception) { message="Could not synchronize comments." }
    }


    suspend fun load(next: String? = null, thread: JSONObject? = null) {
        if (!currentDiscussion()) return
        val ticket = cache.ticket(commentStamp)
        val observed=diskEpoch
        val parentId=thread?.optString("commentId")
        val guard={currentDiscussion() && observed==diskEpoch}
        if(next==null && thread!=null && rootVerified && parentId!=null &&
            (parent?.optString("commentId")!=parentId || replies.isEmpty())) {
            try {
                val cached=disk.read(parentId)
                if(cached!=null && guard()) { parent=thread; replies=cached; replyCursor=null }
            } catch(c:CancellationException) { throw c } catch(_:Exception) {}
        }
        val path = "/community/comments?postId=" + Uri.encode(post) +
            (thread?.let { "&parentId=" + Uri.encode(it.getString("commentId")) } ?: "") +
            (next?.let { "&cursor=" + Uri.encode(it) } ?: "")
        val result = MobsterSession.authenticated("GET", path, expectedId = owner, requestGuard = { currentDiscussion() })
        if (!guard()) return
        val array = result.getJSONArray("items")
        val page = List(array.length()) { array.getJSONObject(it) }
        if (thread != null) {
            parent = thread
            replies = if (next == null) page else (replies + page).distinctBy { it.getString("commentId") }
            replyCursor = if (result.isNull("nextCursor")) null else result.getString("nextCursor")
            applyCounts(result)
            try { disk.save(parentId,replies,next==null,guard) }
            catch(c:CancellationException) { kotlinx.coroutines.currentCoroutineContext().ensureActive() }
            catch(_:Exception) {}
            return
        }
        rows = if (next == null) page else (rows + page).distinctBy { it.getString("commentId") }
        cursor = if (result.isNull("nextCursor")) null else result.getString("nextCursor")
        applyCounts(result)
        rootVerified = true
        MobsterDiscussionSnapshot.encode(rows, cursor)?.let { payload ->
            if (currentDiscussion()) cache.put(ticket, route, 0, payload, refresh = next == null)
        } ?: cache.invalidate(commentStamp,route)
        try { disk.save(null,rows,next==null,guard) }
        catch(c:CancellationException) { kotlinx.coroutines.currentCoroutineContext().ensureActive() }
        catch(_:Exception) {}
    }

    suspend fun refreshReplyThread(thread: JSONObject) {
        val threadId = thread.getString("commentId")
        load()
        val refreshed = rows.firstOrNull { it.optString("commentId") == threadId }
        try {
            // GET replies revalidates the approved root, including blocks. Keep
            // a root from an older loaded page visible only after that succeeds.
            load(thread = refreshed ?: thread)
            if (currentDiscussion() &&
                refreshed == null && parent?.optString("commentId") == threadId) {
                // Keep the authoritative count returned by the thread endpoint.
                val retained = parent ?: thread
                parent = retained
                rows = (rows + retained).distinctBy { it.getString("commentId") }
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (error: Exception) {
            parent = null; replyTarget = null; replies = emptyList(); replyCursor = null
            throw error
        }
    }

    fun run(action: suspend () -> Unit) {
        if (busy || !currentDiscussion()) return
        busy = true
        message = ""
        scope.launch {
            try { if (currentDiscussion()) action() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: AccountError) {
                if (failure.status in setOf(401, 403, 404)) {
                    invalidateDiscussion(); rootVerified = false
                    rows = emptyList(); cursor = null; replies = emptyList(); replyCursor = null; parent = null; replyTarget = null; commentCount = null
                }
                message = "Could not confirm the operation. Refresh or retry."
            }
            catch (_: Exception) { message = "Could not confirm the operation. Refresh or retry." }
            finally { busy = false }
        }
    }
    LaunchedEffect(commentStamp, post, focusCommentId) {
        try {
            if(rows.isEmpty()) {
                val observed=diskEpoch
                try {
                    val cached=disk.read(null)
                    if(cached!=null && currentDiscussion() && diskEpoch==observed && rows.isEmpty()) {
                        rows=cached; cursor=null; rootVerified=false
                    }
                } catch(c:CancellationException) { throw c } catch(_:Exception) {}
            }
            load()
            if(focusCommentId != null) {
                val result=MobsterSession.authenticated("GET","/community/comments?postId="+Uri.encode(post)+"&focus="+Uri.encode(focusCommentId),expectedId=owner, requestGuard = { currentDiscussion() })
                val root=result.optJSONObject("root")
                if(root != null && currentDiscussion()) {
                    rows=(listOf(root)+rows).distinctBy { it.getString("commentId") }
                    result.optJSONObject("reply")?.let { selected ->
                        load(thread=root)
                        replies=(listOf(selected)+replies).distinctBy { it.getString("commentId") }
                    }
                } else message="This comment is no longer available."
            }
        }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (failure: AccountError) {
            if (failure.status in setOf(401, 403, 404)) {
                invalidateDiscussion(); rootVerified = false
                rows = emptyList(); cursor = null; replies = emptyList(); replyCursor = null; parent = null; replyTarget = null; commentCount = null
            }
            message = "Could not load comments."
        }
        catch (_: Exception) { message = "Could not load comments." }
        finally { busy = false }
    }

    var socialRevision by remember(commentStamp,post) { mutableLongStateOf(0L) }
    var appliedSocialRevision by remember(commentStamp,post) { mutableLongStateOf(0L) }
    LaunchedEffect(commentStamp,post) {
        MobsterSocialOutbox.acknowledgements.collect { ack ->
            if(currentDiscussion() && ack.owner==owner && ack.generation==MobsterSession.sessionGeneration.value &&
                ack.route=="/community/comments" && (ack.target==post ||
                    rows.any { it.optString("commentId")==ack.target } ||
                    replies.any { it.optString("commentId")==ack.target })) socialRevision++
        }
    }
    val remoteSocialRevision=MobsterRealtimeRevision(owner,"comments","content")
    val socialRefreshTick=MobsterVisibleSocialRefresh(owner,busy=busy)
    LaunchedEffect(commentStamp,post,socialRevision,busy) {
        if(busy || socialRevision==appliedSocialRevision || !currentDiscussion()) return@LaunchedEffect
        appliedSocialRevision=socialRevision
        run {
            // Treat acknowledgements as invalidation only, preserving access checks.
            invalidateDiscussion()
            val thread=parent
            if(thread!=null) refreshReplyThread(thread) else load()
        }
    }

    MobsterRealtimeRefresh(owner, maxOf(remoteSocialRevision, 0L), busy, initialApplied=remoteSocialRevision) {
        if(currentDiscussion()) socialRevision++
    }
    LaunchedEffect(commentStamp,post,socialRefreshTick) {
        if(currentDiscussion() && socialRefreshTick>0) socialRevision++
    }
    val galleryPicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        val types = galleryMime
        galleryMime = null
        if (uri != null && types != null && MobsterSession.accountId.value == owner) {
            run {
                try {
                    val selected = MobsterCommentGallery.select(context, uri, types)
                    if (currentDiscussion()) {
                        gallery = selected
                        attachment = null
                        pending = null
                    }
                } catch (cancelled: CancellationException) { throw cancelled }
                catch (_: Exception) { message = "Choose a supported image or GIF up to 5 MiB." }
            }
        }
    }
    LaunchedEffect(activeOwner, owner) {
        if (activeOwner != owner) {
            gifPicker = false
            gifError = ""
            gifPending = null
            gallery = null
            attachment = null
            pending = null
            draft = ""
            sourceMime = null
            galleryMime = null
            pickerMime = null
            parent = null; replyTarget = null; replies = emptyList(); replyCursor = null
        }
    }
    if (activeOwner != owner) {
        // Keep the sheet dismissible after sign-out/account switch, but never
        // expose the former account's comments or draft.
        Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                Text("Comments", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
                IconButton(onClick = onBack) { Icon(Icons.Outlined.Close, "Close comments") }
            }
            Text(if (activeOwner == null) "Sign in to view comments." else "Your account changed. Reopen comments to continue.",
                modifier = Modifier.padding(bottom = 24.dp), style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        return
    }

    @Composable
    fun Comment(row: JSONObject, child: Boolean = false) {
        val id = row.getString("commentId")
        var menu by remember(id) { mutableStateOf(false) }
        Row(Modifier.fillMaxWidth().padding(start = if (child) 36.dp else 0.dp)) {
            Box(Modifier.size(if (child) 28.dp else 34.dp)) {
                MobsterProfileAvatar(owner, if (row.isNull("avatarAssetId")) null else row.getString("avatarAssetId"),
                    size = if (child) 28.dp else 34.dp)
            }
            Column(Modifier.weight(1f).padding(start = 10.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(row.optString("username").takeIf { it.isNotBlank() }?.let { "@$it" }
                        ?: row.optString("authorName"), style = MaterialTheme.typography.labelLarge,
                        fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f, fill = false))
                    Text(relativePostTime(row.optString("createdAt")),
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                val commentBody = row.optString("body")
                if (commentBody.isNotBlank()) MobsterEntityText(commentBody, Modifier.padding(top = 4.dp), owner=owner,
                    style = MaterialTheme.typography.bodyMedium)
                else if (row.optJSONObject("attachment") == null && row.optJSONObject("gif") == null)
                    Text("Attachment unavailable",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                row.optJSONObject("attachment")?.takeIf { rootVerified }?.let { media ->
                    CommentAttachment(owner, media.getString("assetId"), imageLoader,
                        media.optString("mimeType") == "image/gif",
                        galleryMedia = media.optString("source") == "comment_gallery")
                }
                row.optJSONObject("gif")?.takeIf { rootVerified }?.let { reference ->
                    MobsterCommentGifReference(owner, reference, gifLoader,
                        useOwnerRecent = row.optString("authorId") == owner)
                }
                if (!rootVerified && (row.optJSONObject("attachment") != null || row.optJSONObject("gif") != null))
                    Text("Media", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (row.optString("state") == "pending") Text(
                    "Only you can see this for now.",
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                val target = MobsterCommentReplyTarget.select(id,
                    row.optString("parentId").takeUnless { row.isNull("parentId") },
                    row.optString("state"), row.optString("username"), row.optString("authorName"),
                    parent?.optString("commentId"))
                if (target != null || row.optString("state") == "pending") {
                    TextButton(enabled = !busy && target != null, onClick = {
                        if (target == null) return@TextButton
                        if (parent?.optString("commentId") == target.rootId) selectReply(target)
                        else run { load(thread = row); selectReply(target) }
                    }) { Text("Reply") }
                    if (!child && target != null) {
                        val count = row.optInt("replyCount")
                        if (count > 0 || isOpenThread(row)) TextButton(enabled = !busy, onClick = {
                            if (isOpenThread(row)) {
                                parent = null
                                replyTarget = null
                                replies = emptyList()
                                replyCursor = null
                            } else run { load(thread = row); replyTarget = null }
                        }) { Text(if (isOpenThread(row)) "Hide replies" else if (count == 1) "1 reply" else "$count replies") }
                    }
                }
            }
            val approved = row.optString("state") == "approved"
            if (approved || row.optString("state") == "pending") {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    val liked = row.optBoolean("liked")
                    IconButton(enabled = !busy && approved, onClick = {
                        run {
                            invalidateDiscussion()
                            val submission=MobsterSocialOutbox.submit(owner,"/community/comments",
                                JSONObject().put("action","like").put("postId",post)
                                    .put("commentId",id).put("liked",!liked),guard={ currentDiscussion() })
                            if(submission is MobsterSocialOutbox.Submission.Queued) {
                                message="Comment reaction queued."
                                return@run
                            }
                            val result=(submission as MobsterSocialOutbox.Submission.Committed).response
                            if (currentDiscussion() && result.getString("commentId") == id) {
                                fun updated(old: JSONObject): JSONObject =
                                    if (old.optString("commentId") == id) JSONObject(old.toString())
                                        .put("liked", result.getBoolean("liked"))
                                        .put("likeCount", result.getLong("likeCount"))
                                    else old
                                rows = rows.map(::updated)
                                replies = replies.map(::updated)
                                parent = parent?.let(::updated)
                            }
                        }
                    }) {
                        Icon(if (liked) Icons.Filled.Favorite else Icons.Outlined.FavoriteBorder,
                            if (liked) "Unlike comment" else "Like comment",
                            tint = if (liked) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    val count = row.optLong("likeCount")
                    if (approved && row.has("likeCount")) Text(count.toString(), style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            Box {
                IconButton(onClick = { menu = true }, enabled = !busy) {
                    Icon(Icons.Outlined.MoreHoriz, "Comment actions")
                }
                DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                    if (row.optString("authorId") == owner)
                        DropdownMenuItem(text = { Text("Delete") }, onClick = { menu = false; remove = id })
                    else DropdownMenuItem(text = { Text("Report") }, onClick = { menu = false; reportComment = id to row.optJSONObject("gif") })
                }
            }
        }
    }

    val keyboardOpen = WindowInsets.ime.getBottom(LocalDensity.current) > 0
    Column(Modifier.fillMaxWidth().fillMaxHeight(if (keyboardOpen) .94f else .56f)
        .imePadding().padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Text(commentCount?.let { "Comments · $it" } ?: "Comments",
                Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
            IconButton(enabled = !busy, onClick = { run { parent = null; replyTarget = null; replies = emptyList(); replyCursor = null; load() } }) {
                Icon(Icons.Outlined.Refresh, "Refresh comments")
            }
            IconButton(onClick = onBack) { Icon(Icons.Outlined.Close, "Close comments") }
        }
        if (busy && rows.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (sendingGallery) Text("Sending attachment…", style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        if (message.isNotBlank()) Text(message, style = MaterialTheme.typography.bodySmall)
        if (!busy && rows.isEmpty() && message.isBlank()) Text("No comments yet.")
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(10.dp),
            contentPadding = PaddingValues(vertical = 8.dp)) {
            rows.forEach { row ->
                item(key = row.getString("commentId")) { Comment(row) }
                if (isOpenThread(row)) {
                    items(replies, key = { it.getString("commentId") }) { Comment(it, true) }
                    replyCursor?.let { next ->
                        item { TextButton(enabled = !busy, onClick = { run { load(next, row) } }) { Text("More replies") } }
                    }
                }
            }
            cursor?.let { next ->
                item { TextButton(enabled = !busy, onClick = { run { load(next) } }) { Text("More comments") } }
            }
        }
        replyTarget?.let { target ->
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text("Replying to ${target.authorLabel}", Modifier.weight(1f),
                    style = MaterialTheme.typography.labelLarge)
                TextButton(enabled = !busy, onClick = { replyTarget = null }) { Text("Cancel") }
            }
        }
        val submittedBody = replyTarget?.body(draft) ?: draft.trim()
        if (submittedBody.length > 2000) Text("Reply including mention is over 2,000 characters.",
            style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.error)
        if (showEmoji) LazyRow(horizontalArrangement = Arrangement.spacedBy(4.dp),
            contentPadding = PaddingValues(vertical = 4.dp)) {
            items(listOf("😀", "😂", "❤️", "🔥", "👏", "🙌", "😍", "👍", "😮", "😢", "🤔", "🎉")) { emoji ->
                Box(Modifier.size(48.dp).clickable(enabled = !busy && draft.length + emoji.length <= 2000) {
                    draft += emoji
                }.semantics { contentDescription = "Insert $emoji" }, contentAlignment = Alignment.Center) {
                    Text(emoji, style = MaterialTheme.typography.headlineSmall)
                }
            }
        }
        gallery?.let { selected ->
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                val preview = remember(selected.key) { ByteBuffer.wrap(selected.bytes).asReadOnlyBuffer() }
                coil.compose.AsyncImage(
                    model = coil.request.ImageRequest.Builder(context).data(preview)
                        .diskCachePolicy(coil.request.CachePolicy.DISABLED)
                        .memoryCachePolicy(coil.request.CachePolicy.DISABLED)
                        .size(240).build(),
                    imageLoader = imageLoader,
                    contentDescription = if (selected.mime == "image/gif") "Selected GIF" else "Selected image",
                    modifier = Modifier.size(96.dp).clip(RoundedCornerShape(10.dp)),
                    contentScale = ContentScale.Fit)
                Spacer(Modifier.weight(1f))
                IconButton(enabled = !busy, onClick = { gallery = null; pending = null }) {
                    Icon(Icons.Outlined.Close, "Remove attachment")
                }
            }
        }
        attachment?.let { selected ->
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.width(100.dp)) {
                    CommentAttachment(owner, selected.getString("contentId"), imageLoader,
                        selected.optString("mimeType") == "image/gif")
                }
                Spacer(Modifier.weight(1f))
                IconButton(enabled = !busy, onClick = { attachment = null; pending = null }) {
                    Icon(Icons.Outlined.Close, "Remove attachment")
                }
            }
        }
        Surface(Modifier.fillMaxWidth().navigationBarsPadding().padding(bottom = 8.dp),
            shape = RoundedCornerShape(24.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconButton(enabled = !busy, onClick = { showEmoji = !showEmoji }) {
                Icon(Icons.Outlined.EmojiEmotions, "Emojis",
                    tint = if (showEmoji) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface)
            }
            MobsterEntityBasicField(value = draft, owner=owner, maxLength=2000, onValueChange = {
                    // Avoid cutting a Unicode surrogate pair at the input limit.
                    if (it.length <= 2000) draft = it
                }, enabled = !busy, maxLines = 4,
                    textStyle = MaterialTheme.typography.bodyMedium.copy(color = MaterialTheme.colorScheme.onSurface),
                    cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
                    modifier = Modifier.weight(1f).padding(horizontal = 6.dp, vertical = 12.dp)
                        .focusRequester(focusRequester)
                        .semantics { contentDescription = if (replying) "Write reply" else "Write comment" },
                    decorationBox = { inner ->
                        Box {
                            if (draft.isEmpty()) Text(if (replying) "Reply…" else "Add a comment…",
                                style = MaterialTheme.typography.bodyMedium,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                            inner()
                        }
                    })
            IconButton(enabled = !busy, onClick = { gifError = ""; gifPicker = true; showEmoji = false }) {
                Icon(Icons.Outlined.Gif, "Search media")
            }
            IconButton(enabled = !busy, onClick = { sourceMime = MobsterCommentGallery.imageTypes }) {
                Icon(Icons.Outlined.Image, "Add attachment")
            }
            val canSend = !busy && submittedBody.length <= 2000 &&
                (replyTarget == null || parent?.optString("commentId") == replyTarget?.rootId) &&
                (draft.isNotBlank() || attachment != null || gallery != null)
            IconButton(enabled = canSend, onClick = {
                val target = replyTarget
                val thread = parent.takeIf { target != null }
                val body = JSONObject().put("action","create").put("postId",post).put("body",submittedBody)
                    .put("parentId", target?.rootId).put("replyToId", target?.childId)
                    .put("attachmentId", attachment?.getString("contentId"))
                val selectedGallery = gallery
                val key = body.toString() + "|" + (selectedGallery?.key ?: "")
                val submission = pending?.takeIf { it.first == key } ?: (key to UUID.randomUUID().toString())
                pending = submission
                run {
                    invalidateDiscussion()
                    val response = if (selectedGallery != null) {
                        sendingGallery = true
                        try {
                            MobsterCommentGallery.send(owner, post, submission.second,
                                target?.rootId, body.getString("body"), selectedGallery, target?.childId)
                        } finally { sendingGallery = false }
                    } else if (attachment==null) {
                        when(val result=MobsterSocialOutbox.submit(owner,"/community/comments",
                            body.put("commentId",submission.second),guard={ currentDiscussion() })) {
                            is MobsterSocialOutbox.Submission.Committed -> result.response
                            MobsterSocialOutbox.Submission.Queued -> {
                                if(currentDiscussion()) {
                                    draft=""; showEmoji=false; pending=null; replyTarget=null
                                    message=if(thread!=null) "Reply queued. It will send when connected." else "Comment queued. It will send when connected."
                                }
                                return@run
                            }
                        }
                    } else MobsterSession.authenticated("POST", "/community/comments",
                        body.put("commentId", submission.second), expectedId = owner, requestGuard = { currentDiscussion() })
                    check(response.optString("commentId") == submission.second)
                    check(response.optString("state") in setOf("pending", "approved"))
                    if (currentDiscussion()) {
                        draft = ""
                        showEmoji = false
                        attachment = null
                        gallery = null
                        pending = null
                        replyTarget = null
                        val noun = if (thread != null) "Reply" else "Comment"
                        message = if (response.optString("state") == "approved") "$noun posted."
                            else "$noun submitted."
                        try { if (thread != null) refreshReplyThread(thread) else load() }
                        catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { message = "$noun submitted. Refresh to see it." }
                    }
                }
            }) {
                Icon(Icons.Outlined.Send, if (replying) "Send reply" else "Send comment",
                    tint = if (canSend) MaterialTheme.colorScheme.primary
                        else MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        }
    }
    if (gifPicker) MobsterCommentGifPicker(owner, gifLoader, postBusy = busy, postError = gifError,
        onDismiss = { gifPicker = false },
        onPost = { gif ->
            if (!busy && MobsterSession.accountId.value == owner) {
                val target = replyTarget
                val thread = parent.takeIf { target != null }
                if (target != null && thread?.optString("commentId") != target.rootId) return@MobsterCommentGifPicker
                val parentId = target?.rootId
                val key = "${gif.identity}:${parentId.orEmpty()}:${target?.childId.orEmpty()}"
                val submission = gifPending?.takeIf { it.first == key } ?: Triple(key, UUID.randomUUID().toString(), gif)
                gifPending = submission
                gifError = ""
                run {
                    invalidateDiscussion()
                    val response = try {
                        MobsterSession.authenticated("POST", "/community/comments", JSONObject()
                            .put("action", "create").put("postId", post).put("body", target?.body("").orEmpty())
                            .put("parentId", parentId).put("replyToId", target?.childId)
                            .put("gif", submission.third.reference(includeDelivery = true))
                            .put("commentId", submission.second), expectedId = owner, requestGuard = { currentDiscussion() }).also {
                            check(it.optString("commentId") == submission.second)
                            check(it.optString("state") in setOf("pending", "approved"))
                        }
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (_: Exception) {
                        gifError = "Could not confirm the media. Tap the same item to retry."
                        return@run
                    }
                    // Record the explicit share only after Mobster confirms submission.
                    // A provider outage must not undo the local comment or cause a duplicate.
                    if (currentDiscussion() && gif.provider == "klipy") {
                        scope.launch {
                            if (!currentDiscussion()) return@launch
                            try { MobsterKlipyClient.share(owner, submission.third) }
                            catch (cancelled: CancellationException) { throw cancelled }
                            catch (_: Exception) { /* Already submitted to Mobster; no automatic retries. */ }
                        }
                    }
                    if (currentDiscussion()) {
                        gifPicker = false
                        gifPending = null
                        message = if (response.optString("state") == "approved") "Media posted."
                            else "Media submitted."
                        // The GIF is its own comment; a text or Gallery draft remains untouched.
                        try { if (thread != null) refreshReplyThread(thread) else load() }
                        catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { message = "Media submitted. Refresh to see it." }
                    }
                }
            }
        },
        onUseLocalFile = { gifPicker = false; sourceMime = MobsterCommentGallery.gifTypes })
    sourceMime?.let { types ->
        ModalBottomSheet(onDismissRequest = { sourceMime = null },
            containerColor = MaterialTheme.colorScheme.background) {
            Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(horizontal = 16.dp, vertical = 8.dp)) {
                Text(if (types == MobsterCommentGallery.gifTypes) "Add GIF file" else "Add attachment",
                    style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(bottom = 8.dp))
                MobsterListRow(Icons.Outlined.Image, "Gallery", onClick = {
                    sourceMime = null
                    galleryMime = types
                    try { galleryPicker.launch(types.toTypedArray()) }
                    catch (_: Exception) {
                        galleryMime = null
                        message = "Gallery unavailable."
                    }
                })
                MobsterListRow(Icons.Outlined.CloudUpload, "My uploads", onClick = {
                    sourceMime = null
                    pickerMime = types
                })
            }
        }
    }
    pickerMime?.let { types ->
        MobsterNativeAssetPicker(owner, onDismiss = { pickerMime = null }, onSelect = {
            attachment = it
            gallery = null
            pending = null
            pickerMime = null
        }, commentMimeTypes = types)
    }
    reportComment?.let { (id, gif) -> MobsterReportDialog(owner,post,id,gif = gif,onDismiss = { reportComment = null }) }
    remove?.let { id ->
        AlertDialog(onDismissRequest = { remove = null }, title = { Text("Delete comment?") },
            text = { Text("Your comment will be removed from this post.") },
            confirmButton = { TextButton(onClick = {
                remove = null
                run {
                    invalidateDiscussion()
                    val submission=MobsterSocialOutbox.submit(owner,"/community/comments",
                        JSONObject().put("action","remove").put("commentId",id),guard={ currentDiscussion() })
                    if(submission is MobsterSocialOutbox.Submission.Queued) {
                        message="Comment removal queued."
                        return@run
                    }
                    if (replyTarget?.commentId == id) replyTarget = null
                    if (parent != null && replies.any { it.optString("commentId") == id }) {
                        parent?.let { thread ->
                            refreshReplyThread(thread)
                        }
                    } else { parent = null; replyTarget = null; replies = emptyList(); replyCursor = null; load() }
                }
            }) { Text("Delete") } },
            dismissButton = { TextButton(onClick = { remove = null }) { Text("Cancel") } })
    }
}


@Composable
private fun CommentAttachment(owner: String, asset: String, loader: coil.ImageLoader, gif: Boolean,
                              galleryMedia: Boolean = false) {
    val context = LocalContext.current
    val activeOwner by MobsterSession.accountId.collectAsState()
    var retry by remember(owner, asset, galleryMedia) { mutableIntStateOf(0) }
    var url by remember(owner, asset, galleryMedia, retry) { mutableStateOf<String?>(null) }
    var failed by remember(owner, asset, galleryMedia, retry) { mutableStateOf(false) }
    LaunchedEffect(owner, asset, galleryMedia, retry, activeOwner) {
        url = null
        failed = false
        if (activeOwner != owner) return@LaunchedEffect
        try {
            val grant = if (galleryMedia) MobsterSession.authenticated("POST",
                "/community/comment-media/" + UUID.fromString(asset).toString(), JSONObject(),
                expectedId = owner) else MobsterCommunityMedia.grant(owner, asset, true)
            check(grant.getString("mediaType") == "image")
            val source = java.net.URI(grant.getString("url"))
            check(source.scheme == "https" && source.host != null && source.userInfo == null && source.fragment == null)
            if (MobsterSession.accountId.value == owner) url = source.toString()
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { failed = true }
    }
    if (activeOwner != owner) return
    val source = url
    if (failed) TextButton(onClick = { retry++ }) { Text("Retry attachment") }
    else if (source != null) coil.compose.AsyncImage(
        model = coil.request.ImageRequest.Builder(context).data(source)
            .diskCachePolicy(coil.request.CachePolicy.DISABLED)
            .memoryCachePolicy(coil.request.CachePolicy.DISABLED)
            .size(480).build(),
        imageLoader = loader, contentDescription = if (gif) "GIF attachment" else "Image attachment",
        modifier = Modifier.fillMaxWidth().heightIn(max = 220.dp).clip(RoundedCornerShape(10.dp)),
        contentScale = ContentScale.Fit, onError = { failed = true })
    else LinearProgressIndicator(Modifier.fillMaxWidth().padding(vertical = 8.dp))
}
