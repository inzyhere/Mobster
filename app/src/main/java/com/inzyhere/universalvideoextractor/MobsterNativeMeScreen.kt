package com.inzyhere.universalvideoextractor

import android.content.Intent
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.clickable
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.draw.clip
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

/** Native account home. Never reads the previous Firebase user's private cache. */
@Composable
internal fun MobsterNativeMeScreen(
    accountId: String,
    onOpenHistory: () -> Unit,
    onOpenDownloads: () -> Unit,
    onOpenSettings: () -> Unit,
    navigationTailClearance: Dp = 0.dp,
    onRootSurfaceChanged: (Boolean) -> Unit = {},
    openUploads: Boolean = false,
    onUploadsOpened: () -> Unit = {}
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var collection by rememberSaveable(accountId) { mutableStateOf<String?>(null) }
    LaunchedEffect(openUploads,accountId) {
        if(openUploads && MobsterSession.accountId.value==accountId) {
            collection="uploads"
            onUploadsOpened()
        }
    }
    var profileMode by rememberSaveable(accountId) { mutableStateOf(true) }
    var editing by remember(accountId) { mutableStateOf(false) }
    var selectedPost by remember(accountId) { mutableStateOf<NativePost?>(null) }
    val gridState = rememberLazyGridState()
    val hubScroll = rememberScrollState()
    var profile by remember(accountId) { mutableStateOf<JSONObject?>(null) }
    var posts by remember(accountId) { mutableStateOf<List<NativePost>>(emptyList()) }
    var postCursor by remember(accountId) { mutableStateOf<String?>(null) }
    var postLoading by remember(accountId) { mutableStateOf(false) }
    var postError by remember(accountId) { mutableStateOf("") }
    var nameDraft by remember(accountId) { mutableStateOf("") }
    var bioDraft by remember(accountId) { mutableStateOf("") }
    var saveBusy by remember(accountId) { mutableStateOf(false) }
    var editError by remember(accountId) { mutableStateOf("") }
    var confirmDiscard by remember(accountId) { mutableStateOf(false) }
    LaunchedEffect(accountId, collection, editing, selectedPost) {
        onRootSurfaceChanged(collection == null && !editing && selectedPost == null)
    }
    collection?.let { kind ->
        BackHandler { collection = null }
        key(kind) {
            when (kind) {
                "community" -> MobsterNativeCommunityScreen(accountId, onBack = { collection = null })
                "notifications" -> MobsterNativeNotificationScreen(accountId, onBack = { collection = null })
                "uploads" -> MobsterNativeUploadsScreen(accountId, onBack = { collection = null })
                "saved-playlists" -> MobsterSavedPlaylistsScreen("native:" + accountId, onBack = { collection = null })
                "saved-music" -> MobsterSavedMusicScreen("native:" + accountId, onBack = { collection = null })
                "moderation" -> MobsterNativeReportQueue(accountId, onBack = { collection = null })
                "account-search" -> MobsterNativeAccountSearch(accountId, onBack = { collection = null })
                "hidden-creators" -> MobsterHiddenCreatorsScreen(accountId, onBack = { collection = null })
                "subscriptions" -> MobsterExternalSubscriptionsScreen(accountId, onBack = { collection = null })
                "followers", "following", "blocked" -> MobsterNativeRelationshipsScreen(
                    accountId, accountId, kind, onBack = { collection = null })
                else -> MobsterNativeLibraryScreen(accountId, kind, onBack = { collection = null })
            }
        }
        return
    }
    selectedPost?.let { post ->
        BackHandler { selectedPost = null }
        Column(Modifier.fillMaxSize()) {
            MobsterV3SocialHeader("", onBack = { selectedPost = null }, close = true)
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState())) {
                NativePostCard(accountId, post, socialLayout = true) { selectedPost = null }
            }
        }
        return
    }
    var canModerate by remember(accountId) { mutableStateOf(false) }
    LaunchedEffect(accountId) {
        try {
            val access = MobsterSession.authenticated("GET", "/moderation/access", expectedId = accountId)
            if (MobsterSession.accountId.value == accountId)
                canModerate = access.optBoolean("content") || access.optBoolean("rights")
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { canModerate = false }
    }
    var loading by remember(accountId) { mutableStateOf(true) }
    var failed by remember(accountId) { mutableStateOf(false) }
    var revision by remember(accountId) { mutableIntStateOf(0) }
    val remoteRevision=MobsterRealtimeRevision(accountId,"profile")
    var avatarBusy by remember(accountId) { mutableStateOf(false) }
    var avatarMessage by remember(accountId) { mutableStateOf("") }
    var signupPhoto by remember(accountId) { mutableStateOf<android.graphics.Bitmap?>(null) }
    var remotePhoto by remember(accountId) { mutableStateOf<android.graphics.Bitmap?>(null) }
    var selectedPhoto by remember(accountId) { mutableStateOf<android.graphics.Bitmap?>(null) }
    var publishPhoto by remember(accountId) { mutableStateOf<android.graphics.Bitmap?>(null) }
    var avatarAttested by remember(accountId) { mutableStateOf(false) }
    fun confirmPhoto(photo: android.graphics.Bitmap) {
        avatarAttested = false
        publishPhoto = photo
    }
    LaunchedEffect(accountId, revision) {
        signupPhoto = readSignupPhoto(context, accountId)
        try {
            val result = MobsterSession.authenticated("POST", "/me/avatar/draft",
                JSONObject().put("action", "get"), expectedId = accountId)
            if (MobsterSession.accountId.value == accountId) remotePhoto = decodeProfilePhotoDraft(result)
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { }
    }
    fun updateAvatar(id: String?) {
        if (avatarBusy || MobsterSession.accountId.value != accountId) return
        avatarBusy = true
        avatarMessage = ""
        scope.launch {
            try {
                val updated = MobsterSession.authenticated("POST", "/me/avatar",
                    JSONObject().put("assetId", id ?: JSONObject.NULL), expectedId = accountId)
                check(if (id == null) updated.has("avatarAssetId") && updated.isNull("avatarAssetId")
                    else updated.optString("avatarAssetId") == id)
                if (MobsterSession.accountId.value == accountId) revision++
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { avatarMessage = "Could not confirm profile photo update." }
            finally { avatarBusy = false }
        }
    }
    val manageAccount = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { revision++ }

    LaunchedEffect(accountId, revision, remoteRevision) {
        loading = true
        failed = false
        try {
            val result = MobsterSession.authenticated("GET", "/me/profile", expectedId = accountId)
            if (MobsterSession.accountId.value == accountId) profile = result
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            if (MobsterSession.accountId.value == accountId) failed = true
        } finally {
            if (MobsterSession.accountId.value == accountId) loading = false
        }
    }

    suspend fun loadPosts(next: String? = null) {
        val result = MobsterSession.authenticated("GET", "/me/posts?limit=20" +
            (next?.let { "&cursor=" + android.net.Uri.encode(it) } ?: ""), expectedId = accountId)
        if (MobsterSession.accountId.value != accountId) return
        val items = result.getJSONArray("items")
        val page = List(items.length()) { items.getJSONObject(it) }.mapNotNull {
            runCatching { NativePost(it) }.getOrNull()
        }
        posts = if (next == null) page else (posts + page).distinctBy { it.id }
        postCursor = result.optString("nextCursor").takeIf {
            !result.isNull("nextCursor") && it.isNotBlank() && it != next
        }
    }
    LaunchedEffect(accountId, profileMode, revision, remoteRevision) {
        if (!profileMode) return@LaunchedEffect
        postLoading = true
        postError = ""
        try { loadPosts() }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { postError = "Could not load your posts." }
        finally { postLoading = false }
    }
    val avatar = profile?.optString("avatarAssetId")?.takeIf { it != "null" && it.isNotBlank() }
    val name = profile?.optString("displayName")?.takeIf { it.isNotBlank() } ?: "Mobster member"
    val handle = profile?.optString("username").orEmpty().takeUnless { it == "null" || it.startsWith("m_") }.orEmpty()
    fun openEditor() {
        profile?.let {
            nameDraft = it.optString("displayName")
            bioDraft = it.optString("bio")
            editError = ""
            editing = true
        }
    }
    if (editing) {
        val dirty = nameDraft != profile?.optString("displayName").orEmpty() ||
            bioDraft != profile?.optString("bio").orEmpty()
        fun closeEditor() {
            if (!saveBusy && !avatarBusy) {
                if (dirty) confirmDiscard = true else editing = false
            }
        }
        BackHandler { closeEditor() }
        Column(Modifier.fillMaxSize().imePadding().padding(horizontal = 16.dp)) {
            MobsterV3SocialHeader("Edit profile", onBack = { closeEditor() }, trailing = {
                TextButton(enabled = !saveBusy && !avatarBusy && dirty, onClick = {
                    saveBusy = true
                    editError = ""
                    scope.launch {
                        try {
                            MobsterSession.authenticated("PATCH", "/me/profile",
                                JSONObject().put("displayName", nameDraft.trim()).put("bio", bioDraft.trim()),
                                expectedId = accountId)
                            if (MobsterSession.accountId.value == accountId) { editing = false; revision++ }
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { editError = "Could not save profile. Your draft is retained." }
                        finally { saveBusy = false }
                    }
                }) { Text("Save", color = if (!saveBusy && dirty) MaterialTheme.colorScheme.primary
                    else MaterialTheme.colorScheme.onSurfaceVariant) }
            })
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(16.dp)) {
                Column(Modifier.fillMaxWidth().padding(vertical = 20.dp),
                    horizontalAlignment = Alignment.CenterHorizontally) {
                    MobsterProfileAvatar(accountId, avatar, size = 84.dp)
                    signupPhoto?.let { draft ->
                        androidx.compose.foundation.Image(draft.asImageBitmap(), "Local profile photo draft", Modifier.size(84.dp).clip(androidx.compose.foundation.shape.CircleShape))
                        Text("Private photo draft · saved on this device.")
                        TextButton(enabled = !avatarBusy && !saveBusy, onClick = { confirmPhoto(draft) }) {
                            Text("Publish as profile photo")
                        }
                        TextButton(enabled = !avatarBusy, onClick = {
                            avatarBusy = true
                            scope.launch {
                                try {
                                    val result = MobsterSession.authenticated("POST", "/me/avatar/draft",
                                        signupPhotoPayload(draft), expectedId = accountId)
                                    if (result.optString("status") != "private_draft") error("Draft not accepted")
                                    discardSignupPhoto(context, accountId)
                                    signupPhoto = null; revision++
                                } catch (cancelled: CancellationException) { throw cancelled }
                                catch (_: Exception) { avatarMessage = "Could not upload photo. Your local draft is retained." }
                                finally { avatarBusy = false }
                            }
                        }) { Text("Retry private upload") }
                        TextButton(onClick = { scope.launch {
                            discardSignupPhoto(context, accountId)
                            signupPhoto = null
                        } }) { Text("Discard draft") }
                    }
                    remotePhoto?.let { draft ->
                        androidx.compose.foundation.Image(draft.asImageBitmap(), "Uploaded private photo draft", Modifier.size(84.dp).clip(androidx.compose.foundation.shape.CircleShape))
                        Text("Private photo draft · not publicly visible on its own.")
                        TextButton(enabled = !avatarBusy && !saveBusy, onClick = { confirmPhoto(draft) }) {
                            Text("Publish as profile photo")
                        }
                        TextButton(enabled = !avatarBusy, onClick = {
                            avatarBusy = true
                            scope.launch {
                                try {
                                    MobsterSession.authenticated("POST", "/me/avatar/draft",
                                        JSONObject().put("action", "delete"), expectedId = accountId)
                                    remotePhoto = null
                                } catch (cancelled: CancellationException) { throw cancelled }
                                catch (_: Exception) { avatarMessage = "Could not remove uploaded draft." }
                                finally { avatarBusy = false }
                            }
                        }) { Text("Remove uploaded draft") }
                    }
                    MobsterSignupPhotoPicker(selectedPhoto, { selectedPhoto = it }, avatarBusy || saveBusy, pickLabel = "Change photo")
                    selectedPhoto?.let { photo ->
                        TextButton(enabled = !avatarBusy && !saveBusy, onClick = { confirmPhoto(photo) }) {
                            Text("Publish as profile photo")
                        }
                    }
                    if (avatar != null) TextButton(enabled = !avatarBusy && !saveBusy, onClick = { updateAvatar(null) }) { Text("Remove photo") }
                }
                if (avatarBusy || saveBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (avatarMessage.isNotBlank()) Text(avatarMessage, color = MaterialTheme.colorScheme.error)
                if (editError.isNotBlank()) Text(editError, color = MaterialTheme.colorScheme.error)
                TextField(nameDraft, { nameDraft = it.take(80) }, enabled = !saveBusy,
                    singleLine = true, modifier = Modifier.fillMaxWidth(), label = { Text("Display name") },
                    colors = TextFieldDefaults.colors(focusedContainerColor = MaterialTheme.colorScheme.background,
                        unfocusedContainerColor = MaterialTheme.colorScheme.background))
                TextField(bioDraft, { bioDraft = it.take(500) }, enabled = !saveBusy,
                    modifier = Modifier.fillMaxWidth(), label = { Text("Bio") }, minLines = 2, maxLines = 5,
                    colors = TextFieldDefaults.colors(focusedContainerColor = MaterialTheme.colorScheme.background,
                        unfocusedContainerColor = MaterialTheme.colorScheme.background))
            }
        }
        publishPhoto?.let { photo ->
            AlertDialog(onDismissRequest = { if (!avatarBusy) publishPhoto = null },
                title = { Text("Publish this profile photo?") },
                text = {
                    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        androidx.compose.foundation.Image(photo.asImageBitmap(), "Profile photo to publish",
                            Modifier.size(84.dp).clip(androidx.compose.foundation.shape.CircleShape))
                        Text("This image will be shown as your public profile photo, not a feed or gallery post. Earlier private drafts remain private.")
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(checked = avatarAttested, onCheckedChange = { avatarAttested = it }, enabled = !avatarBusy)
                            Text("I own this image or have permission to publish it.")
                        }
                    }
                },
                confirmButton = {
                    TextButton(enabled = avatarAttested && !avatarBusy, onClick = {
                        avatarBusy = true
                        avatarMessage = ""
                        val generation = MobsterSession.sessionGeneration.value
                        publishPhoto = null
                        scope.launch {
                            val current = { MobsterSession.accountId.value == accountId &&
                                MobsterSession.sessionGeneration.value == generation }
                            try {
                                val id = MobsterAvatarPublication.publish(context, accountId, photo, current)
                                if (current()) {
                                    profile = profile?.let { JSONObject(it.toString()).put("avatarAssetId", id) }
                                    if (selectedPhoto === photo) selectedPhoto = null
                                    revision++
                                    MobsterHomePublication.published()
                                }
                            } catch (cancelled: CancellationException) { throw cancelled }
                            catch (_: MobsterAvatarPublication.AttachPending) {
                                if (current()) avatarMessage = "Photo uploaded privately, but avatar selection was not confirmed. Retry here."
                            }
                            catch (_: Exception) {
                                if (current()) avatarMessage = "Could not confirm profile photo publication. Your original photo is retained."
                            }
                            finally { avatarBusy = false }
                        }
                    }) { Text("Publish") }
                },
                dismissButton = { TextButton(enabled = !avatarBusy, onClick = { publishPhoto = null }) { Text("Cancel") } })
        }
        if (confirmDiscard) AlertDialog(onDismissRequest = { confirmDiscard = false },
            title = { Text("Discard profile changes?") },
            text = { Text("Unsaved name and bio will be lost.") },
            confirmButton = { TextButton(onClick = { confirmDiscard = false; editing = false }) { Text("Discard") } },
            dismissButton = { TextButton(onClick = { confirmDiscard = false }) { Text("Keep editing") } })
        return
    }

    if (profileMode) {
        MobsterProfileMediaGrid(accountId, gridState, posts, modifier = Modifier.fillMaxSize(),
            tail = navigationTailClearance,
            header = {
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End, verticalAlignment = Alignment.CenterVertically) {
                        IconButton(onClick = { profileMode = false }) {
                            Icon(Icons.Outlined.FolderOpen, "Library", Modifier.size(22.dp))
                        }
                        IconButton(onClick = onOpenSettings) {
                            Icon(Icons.Outlined.Settings, "Settings", Modifier.size(22.dp))
                        }
                    }
                    MobsterProfileIdentity(accountId, profile, name, handle, avatar,
                        onStat = { field ->
                            collection = when (field) { "publishedCount" -> "community"; "followerCount" -> "followers"; else -> "following" }
                        }) {
                        FilledTonalButton(onClick = { openEditor() }, enabled = profile != null && !loading) { Text("Edit profile") }
                        FilledTonalButton(onClick = { collection = "uploads" }) { Text("Upload video") }
                    }
                    if (loading || postLoading) LinearProgressIndicator(Modifier.fillMaxWidth())
                    if (failed || postError.isNotBlank()) {
                        Text(if (failed) "Could not load your profile." else postError, color = MaterialTheme.colorScheme.error)
                        TextButton(onClick = { revision++ }) { Text("Retry") }
                    }
                    Text("Posts", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                    if (!postLoading && posts.isEmpty() && postError.isBlank()) Text("No posts yet.",
                        color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
            },
            footer = if (postCursor != null) ({
                TextButton(enabled = !postLoading, onClick = {
                    val next = postCursor ?: return@TextButton
                    postLoading = true
                    scope.launch {
                        try { loadPosts(next) }
                        catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { postError = "Could not load more posts." }
                        finally { postLoading = false }
                    }
                }) { Text("Load more") }
            }) else null,
            onOpen = { selectedPost = it })
    } else {
        Column(Modifier.fillMaxSize().verticalScroll(hubScroll).padding(bottom = navigationTailClearance + 12.dp)) {
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Row(Modifier.weight(1f).clickable { profileMode = true },
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    MobsterProfileAvatar(accountId, avatar, size = 52.dp)
                    Column(Modifier.weight(1f)) {
                        Text(name, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                            maxLines = 1, overflow = TextOverflow.Ellipsis)
                        if (handle.isNotBlank()) Text("@$handle", style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
                IconButton(onClick = onOpenSettings) { Icon(Icons.Outlined.Settings, "Settings") }
            }
            if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (failed) TextButton(onClick = { revision++ }) { Text("Could not load profile · Retry") }
            NativeMeDestination(Icons.Outlined.History, "History", onOpenHistory)
            NativeMeDestination(Icons.Outlined.Download, "Downloads", onOpenDownloads)
            NativeMeDestination(Icons.Outlined.BookmarkBorder, "Watch later") { collection = "saved" }
            NativeMeDestination(Icons.Outlined.PlaylistPlay, "Saved playlists") { collection = "saved-playlists" }
            NativeMeDestination(Icons.Outlined.MusicNote, "Saved music") { collection = "saved-music" }
            NativeMeDestination(Icons.Outlined.Person, "Subscriptions") { collection = "subscriptions" }
            NativeMeDestination(Icons.Outlined.CloudUpload, "My uploads") { collection = "uploads" }
            NativeMeDestination(Icons.Outlined.Person, "Public profile") { openMobsterPublicProfile(context, accountId, accountId) }
            var showPreferences by remember(accountId) { mutableStateOf(false) }
            NativeMeDestination(Icons.Outlined.Tune, if (showPreferences) "Fewer account options" else "More account options") {
                showPreferences = !showPreferences
            }
            if (showPreferences) {
                NativeMeDestination(Icons.Outlined.PersonSearch, "Find people") { collection = "account-search" }
                NativeMeDestination(Icons.Outlined.Forum, "Posts") { collection = "community" }
                NativeMeDestination(Icons.Outlined.Groups, "Followers") { collection = "followers" }
                NativeMeDestination(Icons.Outlined.Person, "Following") { collection = "following" }
                NativeMeDestination(Icons.Outlined.ThumbUp, "Liked videos") { collection = "liked" }
                NativeMeDestination(Icons.Outlined.ThumbDown, "Disliked videos") { collection = "disliked" }
                NativeMeDestination(Icons.Outlined.Block, "Blocked accounts") { collection = "blocked" }
                NativeMeDestination(Icons.Outlined.VisibilityOff, "Hidden creators") { collection = "hidden-creators" }
                NativeMeDestination(Icons.Outlined.Notifications, "Notifications") { collection = "notifications" }
                if (canModerate) NativeMeDestination(Icons.Outlined.Security, "Moderation") { collection = "moderation" }
                NativeMeDestination(Icons.Outlined.Person, "Manage account") {
                    manageAccount.launch(Intent(context, MobsterAuthenticationActivity::class.java))
                }
            }
        }
    }
}

@Composable
private fun NativeMeDestination(icon: ImageVector, label: String, onClick: () -> Unit) {
    MobsterListRow(icon, label, onClick = onClick)
}
