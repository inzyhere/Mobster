package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.compose.ui.platform.LocalContext
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import android.widget.Toast
import androidx.activity.result.PickVisualMediaRequest
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.CloudQueue
import androidx.compose.material.icons.outlined.FolderOpen
import androidx.compose.ui.Alignment
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.font.FontWeight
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
internal fun MobsterNativeCommunityScreen(owner: String, onBack: () -> Unit, creatorId: String? = null, startComposing: Boolean = false, startGallery: Boolean = false) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var withdrawPost by remember(owner) { mutableStateOf<String?>(null) }
    var own by remember(owner, creatorId) { mutableStateOf(false) }
    var posts by remember(owner, own) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var cursor by remember(owner, own) { mutableStateOf<String?>(null) }
    var loading by remember(owner, own) { mutableStateOf(true) }
    var error by remember(owner, own) { mutableStateOf("") }
    var revision by remember(owner) { mutableIntStateOf(0) }
    val selectionSaver = remember { listSaver<List<PostAttachment>, String>(
        save = { list -> list.map { it.encode().toString() } },
        restore = { list -> list.map { PostAttachment.decode(JSONObject(it)) } }
    ) }
    var draft by rememberSaveable(owner) { mutableStateOf("") }
    var submissionId by rememberSaveable(owner) { mutableStateOf(UUID.randomUUID().toString()) }
    var attachments by rememberSaveable(owner, stateSaver = selectionSaver) {
        mutableStateOf(emptyList<PostAttachment>())
    }
    var attested by rememberSaveable(owner) { mutableStateOf(false) }
    var arranging by rememberSaveable(owner) { mutableStateOf(startGallery) }
    var launchGallery by rememberSaveable(owner) { mutableStateOf(startGallery) }
    var selectingLocal by remember(owner) { mutableStateOf(false) }
    val mediaKinds = attachments.map { it.kind }
    val hasLocal = attachments.any { it.file != null }
    val mayAddMedia = mediaKinds.size < 10 && "audio" !in mediaKinds
    val publicationRevision by MobsterHomePublication.revision.collectAsState()
    var showAttachments by remember(owner) { mutableStateOf(false) }
    var composing by rememberSaveable(owner, startComposing) { mutableStateOf(startComposing && creatorId == null) }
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

    LaunchedEffect(owner, own, revision, composing, publicationRevision) {
        if (composing) { loading = false; return@LaunchedEffect }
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

    LaunchedEffect(owner) {
        MobsterSocialOutbox.acknowledgements.collect { ack ->
            if(ack.owner==owner && ack.generation==MobsterSession.sessionGeneration.value && ack.route=="/me/follow") {
                posts=posts.map { post ->
                    if(post.optString("authorId")==ack.target)
                        JSONObject(post.toString()).put("following",ack.result.getBoolean("following"))
                    else post
                }
            }
        }
    }
    fun setFollowing(target: String, following: Boolean) {
        if (followingBusy != null || loading || owner == target ||
            MobsterSession.accountId.value != owner) return
        followingBusy = target
        message = ""
        scope.launch {
            try {
                val submission=MobsterSocialOutbox.submit(owner,"/me/follow",
                    JSONObject().put("targetId",target).put("following",following))
                if(submission is MobsterSocialOutbox.Submission.Queued) {
                    message="Follow change queued."
                    return@launch
                }
                val response=(submission as MobsterSocialOutbox.Submission.Committed).response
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

    fun addLocal(uris: List<Uri>) {
        if (uris.isEmpty() || !mayAddMedia || selectingLocal || MobsterSession.accountId.value != owner) return
        selectingLocal = true
        message = ""
        scope.launch {
            try {
                val policy = MobsterSession.authenticated("GET", "/me/uploads/policy", expectedId = owner)
                val limit = minOf(1_073_741_824L, policy.optLong("maxUploadBytes"))
                if (!policy.optBoolean("uploadAvailable") || limit <= 0) {
                    message = "Device uploads unavailable. Choose from My uploads."
                    return@launch
                }
                val chosen = attachments.toMutableList()
                for (uri in uris.distinct()) {
                    if (chosen.any { it.file?.uri == uri }) continue
                    val file = MobsterNativeUpload.inspect(context, uri, limit)
                    if (file.mime.startsWith("image/")) {
                        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                            val bounds = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
                            context.contentResolver.openInputStream(uri)?.use {
                                android.graphics.BitmapFactory.decodeStream(it, null, bounds)
                            }
                            require(bounds.outWidth > 0 && bounds.outHeight > 0 && bounds.outMimeType == file.mime)
                        }
                    }
                    chosen += PostAttachment.local(file)
                    if (!MobsterPostMediaPolicy.permits(chosen.map { it.kind })) {
                        message = "Nothing added. Choose up to ten photos and videos, or one audio file."
                        return@launch
                    }
                }
                if (MobsterSession.accountId.value == owner) {
                    attachments = chosen
                    attested = false
                    arranging = true
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) {
                message = "Nothing added. Check file access, supported formats and the 1 GiB per-file limit."
            } finally { selectingLocal = false }
        }
    }
    val gallery = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(10), ::addLocal)
    val documents = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments(), ::addLocal)
    fun openGallery() {
        try {
            gallery.launch(PickVisualMediaRequest.Builder().setOrderedSelection(true).build())
        } catch (_: android.content.ActivityNotFoundException) {
            message = "Gallery unavailable. Choose Files instead."
        }
    }
    LaunchedEffect(launchGallery) {
        if (launchGallery) {
            launchGallery = false
            openGallery()
        }
    }

    fun publish() {
        if (creatorId != null || posting || selectingLocal ||
            (draft.isBlank() && mediaKinds.isEmpty()) ||
            (hasLocal && !attested) ||
            !MobsterPostMediaPolicy.permits(mediaKinds) ||
            MobsterSession.accountId.value != owner) return
        val payload = MobsterBackgroundPost.payload(draft, attachments, attested)
        posting = true
        message = ""
        scope.launch {
            try {
                MobsterBackgroundUploads.enqueue(context, owner, listOf(
                    MobsterBackgroundUploads.Item(owner, submissionId, "New post", "post", payload)))
                if (MobsterSession.accountId.value == owner) {
                    draft = ""
                    attachments = emptyList()
                    attested = false
                    composing = false
                    submissionId = UUID.randomUUID().toString()
                    own = true
                    message = "Post queued. Track progress in My uploads."
                    Toast.makeText(context, message, Toast.LENGTH_LONG).show()
                    if (startComposing) onBack()
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { message = "Could not queue your post. Your draft is retained; retry." }
            finally { posting = false }
        }
    }

    if (creatorId == null && composing) {
        var identity by remember(owner) { mutableStateOf<JSONObject?>(null) }
        var identityFailed by remember(owner) { mutableStateOf(false) }
        var identityRetry by remember(owner) { mutableIntStateOf(0) }
        var discard by remember(owner) { mutableStateOf(false) }
        val focus = LocalFocusManager.current
        LaunchedEffect(owner, identityRetry) {
            identityFailed = false
            try {
                val result = MobsterSession.authenticated("GET", "/me/profile", expectedId = owner)
                if (MobsterSession.accountId.value == owner) identity = result
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { identityFailed = true }
        }
        fun exitEditor() {
            composing = false
            if (startComposing) onBack()
        }
        fun closeEditor() {
            if (posting || selectingLocal) return
            if (arranging) { arranging = false; return }
            if (draft.isNotBlank() || mediaKinds.isNotEmpty()) discard = true else exitEditor()
        }
        BackHandler { closeEditor() }
        Column(Modifier.fillMaxSize().imePadding(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp)) {
                MobsterV3SocialHeader(if (arranging) "Select media" else "New post",
                    onBack = { closeEditor() }, close = !arranging, trailing = {
                        if (arranging) TextButton(enabled = !selectingLocal, onClick = { arranging = false }) {
                            Text("Next", fontWeight = FontWeight.SemiBold)
                        } else TextButton(enabled = !posting && !selectingLocal &&
                            (draft.isNotBlank() || mediaKinds.isNotEmpty()) && (!hasLocal || attested),
                            onClick = { publish() }) { Text("Publish", fontWeight = FontWeight.SemiBold) }
                    })
            }
            if (posting || selectingLocal) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (message.isNotBlank()) Text(message, Modifier.padding(horizontal = 16.dp),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 4.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (attachments.isNotEmpty()) {
                    PostSelectionPreview(owner, attachments, arranging, enabled = !posting && !selectingLocal,
                        onEdit = { arranging = true }, onChange = { updated ->
                            attachments = updated
                            attested = false
                        })
                }
                if (!arranging) {
                    val who = identity
                    MobsterV3AccountRow(owner, who?.optString("displayName").orEmpty().ifBlank { "Your profile" },
                        who?.optString("username")?.takeIf { it.isNotBlank() && !it.startsWith("m_") }?.let { "@$it" }.orEmpty(),
                        who?.optString("avatarAssetId")?.takeIf { it.isNotBlank() && it != "null" })
                    if (who == null && !identityFailed) LinearProgressIndicator(Modifier.fillMaxWidth())
                    if (identityFailed) TextButton(onClick = { identityRetry++ }) { Text("Could not load profile · Retry") }
                    BasicTextField(draft, { draft = it.take(10000) },
                        modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
                        minLines = 2, enabled = !posting,
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                        keyboardActions = KeyboardActions(onDone = { focus.clearFocus() }),
                        textStyle = MaterialTheme.typography.bodyLarge.copy(color = MaterialTheme.colorScheme.onSurface),
                        cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
                        decorationBox = { inner ->
                            Box {
                                if (draft.isEmpty()) Text(if (mediaKinds.isEmpty()) "Write a public post…" else "Add a caption (optional)",
                                    color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyLarge)
                                inner()
                            }
                        })
                    if (hasLocal) {
                        Text("New files appear together in this public post.",
                            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(checked = attested, onCheckedChange = { attested = it }, enabled = !posting)
                            Text("I own these files or have permission to publish them publicly.",
                                style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                }
                if (arranging || attachments.isEmpty()) {
                    if (attachments.isEmpty()) Text("Choose up to 10 photos and videos, or one audio file.",
                        style = MaterialTheme.typography.bodyMedium)
                    if (mayAddMedia && !posting && !selectingLocal) {
                        MobsterListRow(Icons.Outlined.Image, "Gallery", onClick = { openGallery() })
                        MobsterListRow(Icons.Outlined.FolderOpen, "Files", onClick = {
                            try {
                                documents.launch(arrayOf("image/*", "video/*", "audio/*",
                                    "application/octet-stream", "application/ogg", "application/x-matroska"))
                            } catch (_: android.content.ActivityNotFoundException) { message = "Files unavailable." }
                        })
                        MobsterListRow(Icons.Outlined.CloudQueue, "My uploads", onClick = { showAttachments = true })
                    }
                }
            }
        }
        if (showAttachments) MobsterNativeAssetPicker(owner, onDismiss = { showAttachments = false },
            onSelect = { selected ->
                val asset = PostAttachment.decode(selected)
                if (!MobsterPostMediaPolicy.permits(mediaKinds + asset.kind))
                    message = "Choose up to ten photos and videos, or one audio file."
                else {
                    attachments = (attachments + asset).distinctBy { it.key }
                    arranging = true
                    message = ""
                }
                showAttachments = false
            })
        if (discard) AlertDialog(onDismissRequest = { discard = false }, title = { Text("Discard this draft?") },
            text = { Text("The text and selected attachments have not been posted.") },
            confirmButton = { TextButton(onClick = {
                discard = false
                draft = ""
                attachments = emptyList()
                attested = false
                submissionId = UUID.randomUUID().toString()
                exitEditor()
            }) { Text("Discard") } },
            dismissButton = { TextButton(onClick = { discard = false }) { Text("Keep editing") } })
        return
    }
    Column(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Column(Modifier.padding(horizontal = 14.dp)) {
            MobsterV3SocialHeader("Posts", onBack, trailing = {
                if (creatorId == null) IconButton(enabled = !posting,
                    onClick = { composing = true }) { Icon(Icons.Outlined.Edit, "Write a post") }
            })
            withdrawPost?.let { id ->
                AlertDialog(onDismissRequest = { withdrawPost = null }, title = { Text("Withdraw post?") },
                    text = { Text("This removes the post and its media from public view. Independently published uploads are retained.") },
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
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
                if (creatorId == null) {
                    MobsterUnderlineTab("Community", !own) { if (!loading && followingBusy == null) own = false }
                    MobsterUnderlineTab("My posts", own) { if (!loading && followingBusy == null) own = true }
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
                    onAuthor = { openMobsterPublicProfile(context, owner, item.creatorId) },
                    onFollow = if (item.creatorId == owner) null else ({
                        setFollowing(item.creatorId, !post.optBoolean("following"))
                    }),
                    onWithdraw = if (own) ({ withdrawPost = item.id }) else null,
                    socialLayout = true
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
