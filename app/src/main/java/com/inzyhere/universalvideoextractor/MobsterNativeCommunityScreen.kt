package com.inzyhere.universalvideoextractor

import android.net.Uri
import android.content.Intent
import androidx.compose.ui.platform.LocalContext
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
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
internal fun MobsterNativeCommunityScreen(owner: String, onBack: () -> Unit, creatorId: String? = null) {
    var profileTarget by remember(owner) { mutableStateOf<String?>(null) }
    profileTarget?.let { target ->
        BackHandler { profileTarget = null }
        key(target) { MobsterNativePublicProfile(owner, target, onBack = { profileTarget = null }) }
        return
    }
    var commentPost by remember(owner) { mutableStateOf<String?>(null) }
    commentPost?.let { post ->
        BackHandler { commentPost = null }
        key(post) { MobsterNativeCommentScreen(owner, post, onBack = { commentPost = null }) }
        return
    }
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var imagePost by remember(owner) { mutableStateOf<String?>(null) }
    var reportPost by remember(owner) { mutableStateOf<String?>(null) }
    var withdrawPost by remember(owner) { mutableStateOf<String?>(null) }
    var own by remember(owner, creatorId) { mutableStateOf(false) }
    var posts by remember(owner, own) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var cursor by remember(owner, own) { mutableStateOf<String?>(null) }
    var loading by remember(owner, own) { mutableStateOf(true) }
    var error by remember(owner, own) { mutableStateOf("") }
    var revision by remember(owner) { mutableIntStateOf(0) }
    var draft by remember(owner) { mutableStateOf("") }
    var submission by remember(owner) { mutableStateOf<Pair<String, String>?>(null) }
    var attachment by remember(owner) { mutableStateOf<JSONObject?>(null) }
    var showAttachments by remember(owner) { mutableStateOf(false) }
    var posting by remember(owner) { mutableStateOf(false) }
    var followingBusy by remember(owner) { mutableStateOf<String?>(null) }
    var likeBusy by remember(owner) { mutableStateOf<String?>(null) }
    var message by remember(owner) { mutableStateOf("") }

    suspend fun load(mine: Boolean, next: String? = null): Pair<List<JSONObject>, String?> {
        val route = if (creatorId != null) "/community/profiles/" + Uri.encode(creatorId) + "/posts"
            else if (mine) "/me/posts" else "/community/posts"
        val path = route + "?limit=20" +
            (next?.let { "&cursor=" + Uri.encode(it) } ?: "")
        val result = MobsterSession.authenticated("GET", path, expectedId = owner)
        val items = result.getJSONArray("items")
        return List(items.length()) { items.getJSONObject(it) } to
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

    fun setLike(postId: String, liked: Boolean) {
        if (likeBusy != null || followingBusy != null || loading || posting ||
            MobsterSession.accountId.value != owner) return
        likeBusy = postId
        message = ""
        scope.launch {
            try {
                val response = MobsterSession.authenticated("POST", "/community/likes",
                    JSONObject().put("postId", postId).put("liked", liked), expectedId = owner)
                if (MobsterSession.accountId.value == owner && response.getString("postId") == postId) {
                    posts = posts.map { post ->
                        if (post.getString("postId") == postId)
                            JSONObject(post.toString()).put("liked", response.getBoolean("liked"))
                                .put("likeCount", response.getLong("likeCount"))
                        else post
                    }
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { message = "Could not update like. Refresh and retry." }
            finally { likeBusy = null }
        }
    }

    fun publish() {
        if (creatorId != null || posting || (draft.isBlank() && attachment == null) || MobsterSession.accountId.value != owner) return
        val payload = JSONObject().put("postType", attachment?.getString("mediaType") ?: "text")
            .put("body", draft.trim()).put("visibility", "public")
        attachment?.let { payload.put("attachmentContentId", it.getString("contentId")) }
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
                    attachment = null
                    submission = null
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

    Column(Modifier.fillMaxSize().padding(MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        TextButton(onClick = onBack, enabled = !posting) { Text("Back") }
        Text(if (creatorId == null) "Community" else "Published posts", style = MaterialTheme.typography.headlineSmall)
        if (creatorId == null) {
        OutlinedTextField(draft, { draft = it.take(10000) }, modifier = Modifier.fillMaxWidth(),
            label = { Text(if (attachment == null) "Write a public post" else "Add a caption (optional)") },
            minLines = 2, maxLines = 4, enabled = !posting)
        attachment?.let { selected ->
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(selected.optString("fileName").take(60), Modifier.weight(1f))
                TextButton(enabled = !posting, onClick = { attachment = null }) { Text("Remove") }
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(enabled = !posting, onClick = { showAttachments = true }) { Text("Attach media") }
            Button(onClick = { publish() }, enabled = !posting && (draft.isNotBlank() || attachment != null)) {
                Text("Submit for review")
            }
        }
        if (showAttachments) MobsterNativeAssetPicker(owner, onDismiss = { showAttachments = false },
            onSelect = { attachment = it; showAttachments = false })
        }
        imagePost?.let { id ->
            MobsterCommunityImageDialog(owner, id, onDismiss = { imagePost = null })
        }
        reportPost?.let { id -> MobsterReportDialog(owner,id,null,onDismiss = { reportPost = null }) }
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
                            if (MobsterSession.accountId.value == owner) revision++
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
            FilterChip(selected = !own, onClick = { own = false }, label = { Text("Community") }, enabled = !loading && followingBusy == null && likeBusy == null)
            FilterChip(selected = own, onClick = { own = true }, label = { Text("My posts") }, enabled = !loading && followingBusy == null && likeBusy == null)
            }
            TextButton(onClick = { revision++ }, enabled = !loading && followingBusy == null && likeBusy == null) { Text("Refresh") }
        }
        if (loading || posting || followingBusy != null || likeBusy != null) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
        if (!loading && error.isBlank() && posts.isEmpty()) Text("No posts yet.")
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(posts, key = { it.getString("postId") }) { post ->
                MobsterGlassSurface(modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (creatorId == null) {
                            TextButton(enabled = !loading && !posting && followingBusy == null && likeBusy == null,
                                onClick = { profileTarget = post.getString("authorId") }) {
                                Text(post.optString("displayName"), style = MaterialTheme.typography.titleSmall)
                            }
                        } else Text(post.optString("displayName"), style = MaterialTheme.typography.titleSmall)
                        post.optString("username").takeIf { it.isNotBlank() }?.let {
                            Text("@" + it, style = MaterialTheme.typography.bodySmall)
                        }
                        val author = post.optString("authorId")
                        if (!own && author.isNotBlank() && author != owner) {
                            val following = post.getBoolean("following")
                            OutlinedButton(enabled = !loading && followingBusy == null && likeBusy == null,
                                onClick = { setFollowing(author, !following) }) {
                                Text(if (following) "Following" else "Follow")
                            }
                        }
                        val postType = post.optString("postType", "text")
                        if (postType != "text") {
                            Text(postType.replaceFirstChar { it.uppercase() } + " attachment",
                                style = MaterialTheme.typography.labelLarge)
                        }
                        Text(post.optString("body"))
                        if (post.optString("moderationState") == "approved" &&
                            post.optString("publicationState") == "published" &&
                            post.optString("visibility") == "public") {
                            if (postType in setOf("image", "video", "audio")) {
                                TextButton(enabled = !loading && !posting, onClick = {
                                    if (MobsterSession.accountId.value == owner) {
                                        val id = post.getString("postId")
                                        if (postType == "image") imagePost = id
                                        else context.startActivity(Intent(context, VideoPlayerActivity::class.java).apply {
                                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_URL, MobsterCommunityMedia.reference(id))
                                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE,
                                                post.optString("body").take(120).ifBlank { "Community media" })
                                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_UPLOADER, post.optString("displayName"))
                                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_PLATFORM, "Mobster")
                                        })
                                    }
                                }) { Text(if (postType == "image") "View image" else "Play " + postType) }
                            }
                            val liked = post.optBoolean("liked")
                            TextButton(enabled = !loading && likeBusy == null && followingBusy == null && !posting,
                                onClick = { setLike(post.getString("postId"), !liked) }) {
                                Text((if (liked) "Liked" else "Like") + " · " + post.optLong("likeCount"))
                            }
                            TextButton(enabled = !loading && likeBusy == null && followingBusy == null && !posting,
                                onClick = { commentPost = post.getString("postId") }) { Text("Comments") }
                            if (author != owner) TextButton(enabled = !loading && !posting,
                                onClick = { reportPost = post.getString("postId") }) { Text("Report") }
                        }
                        if (own && author == owner) TextButton(enabled = !loading && !posting,
                            onClick = { withdrawPost = post.getString("postId") }) { Text("Withdraw post") }
                        if (own && (post.optString("moderationState") != "approved" ||
                                post.optString("publicationState") != "published"))
                            Text("Publication: " + post.optString("publicationState"), style = MaterialTheme.typography.labelSmall)
                    }
                }
            }
            if (cursor != null) item {
                TextButton(enabled = !loading && likeBusy == null && followingBusy == null, onClick = {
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
