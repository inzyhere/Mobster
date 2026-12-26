package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.compose.ui.platform.LocalContext
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import android.widget.Toast
import coil.compose.AsyncImage
import androidx.compose.ui.layout.ContentScale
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
import androidx.compose.material.icons.outlined.Close
import androidx.compose.ui.Alignment
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.font.FontWeight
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
    var localAttachments by remember(owner) { mutableStateOf<List<MobsterNativeUpload.Selection>>(emptyList()) }
    var attested by remember(owner) { mutableStateOf(false) }
    var selectingLocal by remember(owner) { mutableStateOf(false) }
    val mediaKinds = attachments.map { it.optString("mediaType") } +
        localAttachments.map { it.mime.substringBefore('/') }
    val mayAddMedia = mediaKinds.size < 10 && (mediaKinds.isEmpty() || mediaKinds.all { it == "image" })
    val publicationRevision by MobsterHomePublication.revision.collectAsState()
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

    val localPicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        if (uris.isEmpty() || !mayAddMedia || MobsterSession.accountId.value != owner) return@rememberLauncherForActivityResult
        selectingLocal = true
        scope.launch {
            try {
                val policy = MobsterSession.authenticated("GET", "/me/uploads/policy", expectedId = owner)
                val limit = policy.optLong("maxUploadBytes")
                require(policy.optBoolean("uploadAvailable") && limit > 0) {
                    "Platform storage unavailable. Choose existing media from My uploads."
                }
                val chosen = mutableListOf<MobsterNativeUpload.Selection>()
                val selectedKinds = mediaKinds.toMutableList()
                var rejected = 0
                for (uri in uris.distinct()) {
                    if (localAttachments.any { it.uri == uri }) continue
                    val file = try { MobsterNativeUpload.inspect(context, uri, limit) }
                        catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { rejected++; continue }
                    val kind = file.mime.substringBefore('/')
                    if (!MobsterBackgroundPost.validateMediaKinds(selectedKinds + kind)) { rejected++; continue }
                    chosen += file
                    selectedKinds += kind
                }
                if (MobsterSession.accountId.value == owner) {
                    localAttachments = localAttachments + chosen
                    if (chosen.isNotEmpty()) attested = false
                    message = if (rejected > 0) "$rejected files not added. Choose up to ten images or one video/audio file." else ""
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { message = "Could not add files. Check available storage or choose existing media." }
            finally { selectingLocal = false }
        }
    }

    fun publish() {
        if (creatorId != null || posting || selectingLocal ||
            (draft.isBlank() && mediaKinds.isEmpty()) ||
            (localAttachments.isNotEmpty() && !attested) ||
            !MobsterBackgroundPost.validateMediaKinds(mediaKinds) ||
            MobsterSession.accountId.value != owner) return
        val payload = JSONObject().put("body", draft.trim())
            .put("attested", attested)
            .put("existingAttachments", org.json.JSONArray(attachments.map {
                JSONObject().put("contentId", it.getString("contentId")).put("mediaType", it.getString("mediaType"))
            }))
            .put("localAttachments", org.json.JSONArray(localAttachments.map(MobsterBackgroundPost::localPayload)))
        val serialized = payload.toString()
        val pending = submission?.takeIf { it.first == serialized } ?: (serialized to UUID.randomUUID().toString())
        submission = pending
        posting = true
        message = ""
        scope.launch {
            try {
                MobsterBackgroundUploads.enqueue(context, owner, listOf(
                    MobsterBackgroundUploads.Item(owner, pending.second, "New post", "post", JSONObject(pending.first))))
                if (MobsterSession.accountId.value == owner) {
                    draft = ""
                    attachments = emptyList()
                    localAttachments = emptyList()
                    attested = false
                    composing = false
                    submission = null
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
            if (draft.isNotBlank() || mediaKinds.isNotEmpty()) discard = true else exitEditor()
        }
        BackHandler { closeEditor() }
        Column(Modifier.fillMaxSize().imePadding(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp)) {
                MobsterV3SocialHeader("New post", onBack = { closeEditor() }, close = true, trailing = {
                    TextButton(enabled = !posting && !selectingLocal && (draft.isNotBlank() || mediaKinds.isNotEmpty()) &&
                        (localAttachments.isEmpty() || attested),
                        onClick = { publish() }) { Text("Post", fontWeight = FontWeight.SemiBold) }
                })
            }
            if (posting || selectingLocal) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (message.isNotBlank()) Text(message, Modifier.padding(horizontal = 16.dp),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 4.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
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
                @Composable fun SelectedPreview(asset: JSONObject, modifier: Modifier = Modifier) {
                    val media = remember(asset) {
                        runCatching { NativePost(JSONObject(asset.toString()).put("assetId", asset.getString("contentId"))) }.getOrNull()
                    }
                    Box(modifier) {
                        if (media != null) MobsterV3NativeMedia(owner, media, Modifier.fillMaxSize())
                        else Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.surfaceVariant) {
                            Box(contentAlignment = Alignment.Center) {
                                Text(asset.optString("title").ifBlank { "Selected attachment" })
                            }
                        }
                        Surface(Modifier.align(Alignment.TopEnd).padding(4.dp), shape = androidx.compose.foundation.shape.CircleShape,
                            color = MaterialTheme.colorScheme.surface.copy(alpha = .92f)) {
                            IconButton(enabled = !posting, onClick = { attachments = attachments - asset }) {
                                Icon(Icons.Outlined.Close, "Remove attachment")
                            }
                        }
                    }
                }
                if (attachments.size == 1) SelectedPreview(attachments.first(), Modifier.fillMaxWidth().aspectRatio(1.72f))
                else if (attachments.size > 1) LazyRow(Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    items(attachments, key = { it.getString("contentId") }) { asset ->
                        SelectedPreview(asset, Modifier.size(width = 256.dp, height = 160.dp))
                    }
                }
                if (localAttachments.isNotEmpty()) {
                    LazyRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        items(localAttachments, key = { it.key }) { file ->
                            Box(Modifier.size(160.dp, 116.dp)) {
                                if (file.mime.startsWith("image/")) AsyncImage(model = file.uri,
                                    contentDescription = file.name, contentScale = ContentScale.Crop,
                                    modifier = Modifier.fillMaxSize())
                                else Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.surfaceVariant) {
                                    Box(Modifier.padding(12.dp), contentAlignment = Alignment.Center) {
                                        Text(file.name, maxLines = 3)
                                    }
                                }
                                Surface(Modifier.align(Alignment.TopEnd), shape = androidx.compose.foundation.shape.CircleShape,
                                    color = MaterialTheme.colorScheme.surface) {
                                    IconButton(enabled = !posting, onClick = {
                                        localAttachments = localAttachments.filterNot { it.key == file.key }
                                        attested = false
                                    }) { Icon(Icons.Outlined.Close, "Remove file") }
                                }
                            }
                        }
                    }
                    Text("New files will be published to your public uploads and attached to this post. If posting fails or is cancelled after upload, published files may remain in My uploads.",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(checked = attested, onCheckedChange = { attested = it }, enabled = !posting)
                        Text("I own these files or have permission to publish them publicly.",
                            style = MaterialTheme.typography.bodyMedium)
                    }
                }
                MobsterListRow(Icons.Outlined.Image, "Choose from My uploads",
                    onClick = if (!posting && !selectingLocal && mayAddMedia) ({ showAttachments = true }) else null)
                MobsterListRow(Icons.Outlined.Image, "Add from device",
                    onClick = if (!posting && !selectingLocal && mayAddMedia) ({
                        localPicker.launch(if (mediaKinds.isEmpty())
                            arrayOf("image/*", "video/*", "audio/*", "application/octet-stream", "application/ogg")
                            else arrayOf("image/*"))
                    }) else null)
            }
        }
        if (showAttachments) MobsterNativeAssetPicker(owner, onDismiss = { showAttachments = false },
            onSelect = { selected ->
                if (!MobsterBackgroundPost.validateMediaKinds(mediaKinds + selected.optString("mediaType")))
                    message = "Choose up to ten images or one video/audio file."
                else attachments = (attachments + selected).distinctBy { it.getString("contentId") }
                showAttachments = false
            })
        if (discard) AlertDialog(onDismissRequest = { discard = false }, title = { Text("Discard this draft?") },
            text = { Text("The text and selected attachments have not been posted.") },
            confirmButton = { TextButton(onClick = {
                discard = false
                draft = ""
                attachments = emptyList()
                localAttachments = emptyList()
                attested = false
                submission = null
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
