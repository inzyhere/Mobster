package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.compose.ui.platform.LocalContext
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.UUID

@Composable
internal fun MobsterNativeCommunityScreen(owner: String, onBack: () -> Unit, creatorId: String? = null, startComposing: Boolean = false) {
    var profileTarget by remember(owner) { mutableStateOf<String?>(null) }
    profileTarget?.let { target ->
        BackHandler { profileTarget = null }
        key(target) { MobsterNativePublicProfile(owner, target, onBack = { profileTarget = null }) }
        return
    }
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var withdrawPost by remember(owner) { mutableStateOf<String?>(null) }
    var own by remember(owner, creatorId) { mutableStateOf(false) }
    var posts by remember(owner, own) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var cursor by remember(owner, own) { mutableStateOf<String?>(null) }
    var loading by remember(owner, own) { mutableStateOf(true) }
    var error by remember(owner, own) { mutableStateOf("") }
    var revision by remember(owner) { mutableIntStateOf(0) }
    var draft by remember(owner) { mutableStateOf("") }
    var submission by remember(owner) { mutableStateOf<Pair<String, String>?>(null) }
    var attachments by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    val attachment = attachments.firstOrNull()
    var showAttachments by remember(owner) { mutableStateOf(false) }
    var composing by remember(owner, startComposing) { mutableStateOf(startComposing && creatorId == null) }
    var posting by remember(owner) { mutableStateOf(false) }
    var followingBusy by remember(owner) { mutableStateOf<String?>(null) }
    var message by remember(owner) { mutableStateOf("") }
    val remoteRevision=MobsterRealtimeRevision(owner,"content","relationships","profile")
    MobsterRealtimeRefresh(owner,remoteRevision,loading || posting || followingBusy!=null) { revision++ }

    suspend fun load(mine: Boolean, next: String? = null): Pair<List<JSONObject>, String?> {
        val route = if (creatorId != null) "/community/profiles/" + Uri.encode(creatorId) + "/posts"
            else if (mine) "/me/posts" else "/community/posts"
        val path = route + "?limit=20" +
            (next?.let { "&cursor=" + Uri.encode(it) } ?: "")
        val result = MobsterSession.authenticated("GET", path, expectedId = owner)
        val items = result.getJSONArray("items")
        val visible = List(items.length()) { items.getJSONObject(it) }.filterNot {
            !mine && creatorId == null && (it.optBoolean("notInterested") ||
                isCreatorSuppressed(FeedEngagement.hiddenCreators(context), "Mobster",
                    it.optString("displayName"), it.optString("authorId")))
        }
        return visible to
            (if (result.isNull("nextCursor")) null else result.getString("nextCursor"))
    }

    LaunchedEffect(owner, own, revision) {
        loading = true
        error = ""
        try {
            val (rows, next) = load(own)
            if (MobsterSession.accountId.value == owner) {
                posts = rows
                cursor = next
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { error = "Could not load posts." }
        finally { loading = false }
    }

    fun setFollowing(target: String, following: Boolean) {
        if (followingBusy != null || loading || owner == target ||
            MobsterSession.accountId.value != owner) return
        followingBusy = target
        message = ""
        scope.launch {
            try {
                val response = MobsterSession.authenticated("POST", "/me/follow",
                    JSONObject().put("targetId", target).put("following", following), expectedId = owner)
                if (MobsterSession.accountId.value == owner && response.getString("targetId") == target) {
                    val selected = response.getBoolean("following")
                    posts = posts.map { post ->
                        if (post.optString("authorId") == target)
                            JSONObject(post.toString()).put("following", selected)
                        else post
                    }
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { message = "Could not update follow status. Refresh and retry." }
            finally { followingBusy = null }
        }
    }

    fun publish() {
        if (creatorId != null || posting || (draft.isBlank() && attachment == null) || MobsterSession.accountId.value != owner) return
        val payload = JSONObject().put("postType", attachment?.getString("mediaType") ?: "text")
            .put("body", draft.trim()).put("visibility", "public")
        if (attachments.size > 1) payload.put("attachmentContentIds",
            org.json.JSONArray(attachments.map { it.getString("contentId") }))
        else attachment?.let { payload.put("attachmentContentId", it.getString("contentId")) }
        val serialized = payload.toString()
        val pending = submission?.takeIf { it.first == serialized } ?: (serialized to UUID.randomUUID().toString())
        submission = pending
        posting = true
        message = ""
        scope.launch {
            try {
                val response = MobsterSession.authenticated("POST", "/social/posts",
                    JSONObject(pending.first), expectedId = owner, idempotencyKey = pending.second)
                if (MobsterSession.accountId.value == owner) {
                    draft = ""
                    attachments = emptyList()
                    composing = false
                    submission = null
                    MobsterHomePublication.published()
                    own = true
                    revision++
                    message = if (response.optString("moderationState") == "approved" &&
                        response.optString("publicationState") == "published") "Post published."
                    else "Post saved. Publication is not yet confirmed."
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { message = "Submission could not be confirmed. Retry the same text." }
            finally { posting = false }
        }
    }

    Column(Modifier.fillMaxSize(),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Column(Modifier.padding(horizontal = 14.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                TextButton(onClick = onBack, enabled = !posting) { Text("Back") }
                if (creatorId == null) TextButton(onClick = { composing = !composing }, enabled = !posting) {
                    Text(if (composing) "Close editor" else "Create post")
                }
            }
            if (creatorId == null && composing) {
                OutlinedTextField(draft, { draft = it.take(10000) }, modifier = Modifier.fillMaxWidth(),
                    label = { Text(if (attachment == null) "Write a public post" else "Add a caption (optional)") },
                    minLines = 2, maxLines = 4, enabled = !posting)
                attachment?.let { selected ->
                    if (selected.optString("mediaType") == "image") {
                        LazyRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            items(attachments, key = { it.getString("contentId") }) { image ->
                                InputChip(selected = true, enabled = !posting,
                                    onClick = { attachments = attachments - image },
                                    avatar = { MobsterProfileAvatar(owner, image.getString("contentId")) },
                                    label = { Text("Remove ${attachments.indexOf(image) + 1}") })
                            }
                        }
                    } else TextButton(enabled = !posting, onClick = { attachments = emptyList() }) {
                        Text("Remove ${selected.optString("mediaType")}")
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(enabled = !posting && attachments.size < 10 &&
                        (attachment == null || attachment.optString("mediaType") == "image"),
                        onClick = { showAttachments = true }) { Text(if (attachment == null) "Add media" else "Add image") }
                    Button(onClick = { publish() }, enabled = !posting && (draft.isNotBlank() || attachment != null)) {
                        Text("Post")
                    }
                }
                if (showAttachments) MobsterNativeAssetPicker(owner, onDismiss = { showAttachments = false },
                    onSelect = { selected ->
                        if (attachments.isNotEmpty() && selected.optString("mediaType") != "image")
                            message = "Only images can be grouped."
                        else attachments = (attachments + selected).distinctBy { it.getString("contentId") }
                        showAttachments = false
                    })
            }
            withdrawPost?.let { id ->
                AlertDialog(onDismissRequest = { withdrawPost = null }, title = { Text("Withdraw post?") },
                    text = { Text("This removes the post from public listings. The original media asset is retained.") },
                    confirmButton = { TextButton(onClick = {
                        withdrawPost = null
                        posting = true
                        scope.launch {
                            try {
                                MobsterSession.authenticated("POST","/me/posts/withdraw",
                                    JSONObject().put("postId",id),expectedId = owner)
                                if (MobsterSession.accountId.value == owner) { revision++; MobsterHomePublication.published() }
                            } catch (cancelled: CancellationException) { throw cancelled }
                            catch (_: Exception) { message = "Could not confirm withdrawal. Refresh and retry." }
                            finally { posting = false }
                        }
                    }) { Text("Withdraw") } },
                    dismissButton = { TextButton(onClick = { withdrawPost = null }) { Text("Cancel") } })
            }
            if (message.isNotBlank()) Text(message, style = MaterialTheme.typography.bodySmall)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (creatorId == null) {
                FilterChip(selected = !own, onClick = { own = false }, label = { Text("Community") }, enabled = !loading && followingBusy == null)
                FilterChip(selected = own, onClick = { own = true }, label = { Text("My posts") }, enabled = !loading && followingBusy == null)
                }
                TextButton(onClick = { revision++ }, enabled = !loading && followingBusy == null) { Text("Refresh") }
            }
            if (loading || posting || followingBusy != null) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
            if (!loading && error.isBlank() && posts.isEmpty()) Text("No posts yet.")
        }
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(posts, key = { it.getString("postId") }) { post ->
                val item = remember(post) { NativePost(post) }
                NativePostCard(owner, item,
                    onAuthor = if (creatorId == null) ({ profileTarget = item.creatorId }) else null,
                    onFollow = if (item.creatorId == owner) null else ({
                        setFollowing(item.creatorId, !post.optBoolean("following"))
                    }),
                    onWithdraw = if (own) ({ withdrawPost = item.id }) else null
                ) { all ->
                    posts = posts.filterNot { it.optString("postId") == item.id ||
                        (all && it.optString("authorId") == item.creatorId) }
                }
            }
            if (cursor != null) item {
                TextButton(enabled = !loading && followingBusy == null, onClick = {
                    val next = cursor ?: return@TextButton
                    val mine = own
                    val version = revision
                    loading = true
                    scope.launch {
                        try {
                            val (rows, following) = load(mine, next)
                            if (MobsterSession.accountId.value == owner && own == mine && revision == version) {
                                posts = (posts + rows).distinctBy { it.getString("postId") }
                                cursor = following
                            }
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { error = "Could not load more posts." }
                        finally { loading = false }
                    }
                }) { Text("Load more") }
            }
        }
    }
}
