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
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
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
import androidx.paging.LoadState
import androidx.paging.compose.collectAsLazyPagingItems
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
    val generation by MobsterSession.sessionGeneration.collectAsState()
    val profileStamp = remember(accountId, generation) { MobsterSurfaceMemoryCache.Scope(accountId, generation) }
    val warmProfile = MobsterWarmSurfaceCache.memory
    fun currentProfileScope() = MobsterSession.accountId.value == accountId &&
        MobsterSession.sessionGeneration.value == profileStamp.generation
    fun invalidateProfile() { if (currentProfileScope()) warmProfile.invalidate(profileStamp, MobsterProfileSnapshot.OWN_ROUTE) }
    var collection by rememberSaveable(accountId, generation) { mutableStateOf<String?>(null) }
    LaunchedEffect(openUploads,accountId) {
        if(openUploads && MobsterSession.accountId.value==accountId) {
            collection="uploads"
            onUploadsOpened()
        }
    }
    var profileMode by rememberSaveable(accountId, generation) { mutableStateOf(true) }
    var editing by remember(profileStamp) { mutableStateOf(false) }
    var selectedPost by remember(profileStamp) { mutableStateOf<NativePost?>(null) }
    val hubScroll = rememberScrollState()
    var profile by remember(profileStamp) { mutableStateOf(if (currentProfileScope())
        warmProfile.read(profileStamp, MobsterProfileSnapshot.OWN_ROUTE, Long.MIN_VALUE)?.payload?.let(MobsterProfileSnapshot::decode)
        else null) }
    var nameDraft by remember(profileStamp) { mutableStateOf("") }
    var bioDraft by remember(profileStamp) { mutableStateOf("") }
    var saveBusy by remember(profileStamp) { mutableStateOf(false) }
    var editError by remember(profileStamp) { mutableStateOf("") }
    var confirmDiscard by remember(profileStamp) { mutableStateOf(false) }
    LaunchedEffect(accountId, collection, editing, selectedPost) {
        onRootSurfaceChanged(collection == null && !editing && selectedPost == null)
    }
    var canModerate by remember(profileStamp) { mutableStateOf(false) }
    LaunchedEffect(profileStamp) {
        try {
            val access = MobsterSession.authenticated("GET", "/moderation/access", expectedId = accountId)
            if (currentProfileScope())
                canModerate = access.optBoolean("content") || access.optBoolean("rights")
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { canModerate = false }
    }
    var loading by remember(profileStamp) { mutableStateOf(profile == null) }
    var failed by remember(profileStamp) { mutableStateOf(false) }
    var revision by remember(profileStamp) { mutableIntStateOf(0) }
    val remoteRevision=MobsterRealtimeRevision(accountId,"profile","relationships","content")
    val contentRevision=MobsterRealtimeRevision(accountId,"content","profile")
    val publicationRevision by MobsterHomePublication.revision.collectAsState()
    val latestContent = rememberUpdatedState(contentRevision)
    val latestPublication = rememberUpdatedState(publicationRevision)
    val profileRepository = remember(profileStamp) {
        MobsterOwnProfileRepository(context, accountId, generation, contentRevision = { latestContent.value },
            publicationRevision = { latestPublication.value })
    }
    var signupPhoto by remember(profileStamp) { mutableStateOf<android.graphics.Bitmap?>(null) }
    var remotePhoto by remember(profileStamp) { mutableStateOf<android.graphics.Bitmap?>(null) }
    var selectedPhoto by remember(profileStamp) { mutableStateOf<android.graphics.Bitmap?>(null) }
    var removePhoto by remember(profileStamp) { mutableStateOf(false) }
    var savedPhotoMenu by remember(profileStamp) { mutableStateOf(false) }
    LaunchedEffect(profileStamp, editing, revision) {
        if (!editing || !currentProfileScope()) return@LaunchedEffect
        signupPhoto = readSignupPhoto(context, accountId)
        try {
            val result = MobsterSession.authenticated("POST", "/me/avatar/draft",
                JSONObject().put("action", "get"), expectedId = accountId)
            if (currentProfileScope()) remotePhoto = decodeProfilePhotoDraft(result)
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { }
    }
    val manageAccount = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { invalidateProfile(); revision++ }

    LaunchedEffect(profileStamp) {
        MobsterSocialOutbox.acknowledgements.collect { ack ->
            if(currentProfileScope() && ack.owner==accountId && ack.generation==generation &&
                ack.route=="/me/follow") {
                invalidateProfile()
                revision++
            }
        }
    }
    val refreshTick = MobsterVisibleSocialRefresh(accountId, collection == null && selectedPost == null && !editing && profileMode, loading || saveBusy)
    LaunchedEffect(profileStamp, revision, remoteRevision, refreshTick, collection) {
        if (collection != null) return@LaunchedEffect
        if (!currentProfileScope()) return@LaunchedEffect
        failed = false
        if (profile == null && revision == 0) {
            try { profileRepository.readHeader()?.takeIf { currentProfileScope() }?.let { profile = it } }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { /* Continue to network on database failure. */ }
        }
        // Warm storage is a display snapshot, never proof that social counts are current.
        // Revalidate with ETag without hiding a previously loaded profile.
        loading = profile == null
        val ticket = warmProfile.ticket(profileStamp)
        try {
            val previous=profile
            val validator=MobsterProfileSnapshot.validator(previous?.optString("_etag"))
            val response=MobsterSession.authenticated("GET","/me/profile?view=header",expectedId=accountId,
                requestGuard={currentProfileScope()},profileValidator=validator)
            val result=if(response.optBoolean("_notModified")) {
                check(previous!=null && validator!=null && response.optString("_etag")==validator)
                previous
            } else response
            if (currentProfileScope()) {
                profile = result
                MobsterProfileSnapshot.encode(result)?.let {
                    warmProfile.put(ticket, MobsterProfileSnapshot.OWN_ROUTE, remoteRevision, it, refresh = true)
                    try { profileRepository.saveHeader(result) }
                    catch (cancelled: CancellationException) { throw cancelled }
                    catch (_: Exception) { /* Live profile remains displayed. */ }
                }
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (failure: AccountError) {
            if (currentProfileScope()) {
                if (failure.status in setOf(401, 403, 404)) {
                    invalidateProfile(); profile = null
                    try { profileRepository.clearHeader() } catch (cancelled: CancellationException) { throw cancelled } catch (_: Exception) {}
                }
                failed = true
            }
        } catch (_: Exception) {
            if (currentProfileScope()) failed = true
        } finally {
            if (currentProfileScope()) loading = false
        }
    }

    // Own and visitor views share the same lazy, persistent media-tab model.
    // The collectors remain mounted while child details/editor/library is open.
    val media = rememberMobsterProfileContent(accountId, accountId, generation,
        contentRevision, publicationRevision, revision, currentProfileScope())
    val ownProfileRequest by MobsterOwnProfileNavigation.requests.collectAsState()
    LaunchedEffect(ownProfileRequest,profileStamp) {
        val request = ownProfileRequest ?: return@LaunchedEffect
        if (MobsterOwnProfileNavigation.consume(request,accountId,generation)) {
            collection = null
            selectedPost = null
            editing = false
            profileMode = true
        }
    }

    collection?.let { kind ->
        BackHandler { collection = null }
        key(kind) {
            when (kind) {
                "privacy" -> MobsterPrivacySettings(accountId) { collection=null }
                "mentions" -> Column { CreationHeader("Mentions",{collection=null});MobsterMentionPreferences(accountId) }
                "community" -> MobsterNativeCommunityScreen(accountId, onBack = { collection = null })
                "notifications" -> MobsterNativeNotificationScreen(accountId, onBack = { collection = null })
                "uploads" -> MobsterNativeUploadsScreen(accountId, onBack = { collection = null })
                "saved-playlists" -> MobsterSavedPlaylistsScreen("native:" + accountId, onBack = { collection = null })
                "saved-music" -> MobsterSavedMusicScreen("native:" + accountId, onBack = { collection = null })
                "account-status" -> MobsterModerationNoticeScreen(accountId, onBack = { collection = null })
                "rights-claims" -> MobsterRightsClaimsScreen(accountId, onBack = { collection = null })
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
    val avatar = profile?.optString("avatarAssetId")?.takeIf { it != "null" && it.isNotBlank() }
    val name = profile?.optString("displayName")?.takeIf { it.isNotBlank() } ?: "Mobster member"
    val handle = profile?.optString("username").orEmpty().takeUnless { it == "null" || it.startsWith("m_") }.orEmpty()
    fun openEditor() {
        profile?.let {
            nameDraft = it.optString("displayName")
            bioDraft = it.optString("bio")
            selectedPhoto = null
            removePhoto = false
            savedPhotoMenu = false
            editError = ""
            editing = true
        }
    }
    if (editing) {
        val fieldsDirty = nameDraft != profile?.optString("displayName").orEmpty() ||
            bioDraft != profile?.optString("bio").orEmpty()
        val photoAction = profilePhotoEditAction(selectedPhoto != null, removePhoto, avatar != null)
        val dirty = fieldsDirty || photoAction != ProfilePhotoEditAction.Keep
        fun choosePhoto(photo: android.graphics.Bitmap?) {
            selectedPhoto = photo
            removePhoto = false
            savedPhotoMenu = false
            editError = ""
        }
        fun closeEditor() {
            if (!saveBusy) {
                if (dirty) confirmDiscard = true else editing = false
            }
        }
        BackHandler { closeEditor() }
        Column(Modifier.fillMaxSize().imePadding().padding(horizontal = 16.dp)) {
            MobsterV3SocialHeader("Edit profile", onBack = { closeEditor() }, trailing = {
                TextButton(enabled = !saveBusy && dirty, onClick = {
                    saveBusy = true
                    invalidateProfile()
                    editError = ""
                    val photo = selectedPhoto
                    val generation = MobsterSession.sessionGeneration.value
                    val current = { MobsterSession.accountId.value == accountId &&
                        MobsterSession.sessionGeneration.value == generation }
                    scope.launch {
                        try {
                            if (!current()) return@launch
                            try {
                                when (photoAction) {
                                    ProfilePhotoEditAction.Replace -> {
                                        // Save confirms rights and public profile visibility as disclosed below.
                                        val id = MobsterAvatarPublication.publish(context, accountId,
                                            requireNotNull(photo), current)
                                        if (!current()) return@launch
                                        profile = profile?.let { JSONObject(it.toString()).put("avatarAssetId", id) }
                                        selectedPhoto = null
                                        MobsterHomePublication.published()
                                    }
                                    ProfilePhotoEditAction.Remove -> {
                                        val result = MobsterSession.authenticated("POST", "/me/avatar",
                                            JSONObject().put("assetId", JSONObject.NULL),
                                            expectedId = accountId, requestGuard = current)
                                        check(result.has("avatarAssetId") && result.isNull("avatarAssetId"))
                                        if (!current()) return@launch
                                        profile = profile?.let { JSONObject(it.toString()).put("avatarAssetId", JSONObject.NULL) }
                                        removePhoto = false
                                        MobsterHomePublication.published()
                                    }
                                    ProfilePhotoEditAction.Keep -> Unit
                                }
                            } catch (cancelled: CancellationException) { throw cancelled }
                            catch (_: MobsterAvatarPublication.AttachPending) {
                                if (current()) editError = "Photo uploaded, but selection was not confirmed. Tap Save to retry."
                                return@launch
                            }
                            catch (_: MobsterAvatarPublication.UploadRejected) {
                                if (current()) editError = "Photo validation failed. Choose the photo again and retry."
                                return@launch
                            }
                            catch (_: Exception) {
                                if (current()) editError = "Could not update your photo. Tap Save to retry."
                                return@launch
                            }
                            if (!current()) return@launch
                            if (fieldsDirty) {
                                MobsterSession.authenticated("PATCH", "/me/profile",
                                    JSONObject().put("displayName", nameDraft.trim()).put("bio", bioDraft.trim()),
                                    expectedId = accountId, requestGuard = current)
                            }
                            if (current()) {
                                editing = false
                                revision++
                            }
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) {
                            if (current()) {
                                editError = "Could not save your name or bio. Tap Save to retry."
                                revision++
                            }
                        } finally { saveBusy = false }
                    }
                }) { Text("Save", color = if (!saveBusy && dirty) MaterialTheme.colorScheme.primary
                    else MaterialTheme.colorScheme.onSurfaceVariant) }
            })
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Column(Modifier.fillMaxWidth().padding(top = 12.dp, bottom = 4.dp),
                    horizontalAlignment = Alignment.CenterHorizontally) {
                    val preview = selectedPhoto
                    if (preview != null) {
                        androidx.compose.foundation.Image(preview.asImageBitmap(), "Profile photo preview",
                            Modifier.size(96.dp).clip(androidx.compose.foundation.shape.CircleShape))
                    } else {
                        MobsterProfileAvatar(accountId, if (removePhoto) null else avatar, size = 96.dp)
                    }
                    MobsterSignupPhotoPicker(selectedPhoto, { choosePhoto(it) }, saveBusy,
                        pickLabel = "Change photo", showPreviewAndRemove = false)
                    if (preview != null) {
                        TextButton(enabled = !saveBusy, onClick = { choosePhoto(null) }) {
                            Text(if (avatar != null) "Undo photo change" else "Remove photo",
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    } else if (!removePhoto && avatar != null) {
                        TextButton(enabled = !saveBusy, onClick = {
                            removePhoto = true
                            editError = ""
                        }) { Text("Remove photo", color = MaterialTheme.colorScheme.onSurfaceVariant) }
                    } else if (removePhoto) {
                        TextButton(enabled = !saveBusy, onClick = { removePhoto = false; editError = "" }) {
                            Text("Undo removal")
                        }
                    }
                    if (preview == null && !removePhoto && (signupPhoto != null || remotePhoto != null)) {
                        Box {
                            TextButton(enabled = !saveBusy, onClick = { savedPhotoMenu = true }) {
                                Text("Use saved photo")
                            }
                            DropdownMenu(expanded = savedPhotoMenu, onDismissRequest = { savedPhotoMenu = false }) {
                                signupPhoto?.let { draft ->
                                    DropdownMenuItem(text = { Text("On this device") }, onClick = { choosePhoto(draft) })
                                }
                                remotePhoto?.let { draft ->
                                    DropdownMenuItem(text = { Text("Private uploaded draft") }, onClick = { choosePhoto(draft) })
                                }
                            }
                        }
                    }
                    if (preview != null) Text(
                        "By saving, you confirm you own this photo or have permission to use it as your public profile photo.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(horizontal = 12.dp)
                    )
                }
                if (saveBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (editError.isNotBlank()) Text(editError, color = MaterialTheme.colorScheme.error,
                    style = MaterialTheme.typography.bodySmall)
                TextField(nameDraft, { nameDraft = it.take(80) }, enabled = !saveBusy,
                    singleLine = true, modifier = Modifier.fillMaxWidth(), label = { Text("Display name") },
                    colors = TextFieldDefaults.colors(focusedContainerColor = MaterialTheme.colorScheme.background,
                        unfocusedContainerColor = MaterialTheme.colorScheme.background))
                MobsterEntityFilledField(bioDraft, { bioDraft = it }, owner=accountId,maxLength=500, enabled = !saveBusy,
                    modifier = Modifier.fillMaxWidth(), label = { Text("Bio") }, minLines = 2, maxLines = 5,
                    colors = TextFieldDefaults.colors(focusedContainerColor = MaterialTheme.colorScheme.background,
                        unfocusedContainerColor = MaterialTheme.colorScheme.background))
            }
        }
        if (confirmDiscard) AlertDialog(onDismissRequest = { confirmDiscard = false },
            title = { Text("Discard profile changes?") },
            text = { Text("Unsaved photo, name and bio changes will be lost.") },
            confirmButton = { TextButton(onClick = {
                confirmDiscard = false; selectedPhoto = null; removePhoto = false; editing = false
            }) { Text("Discard") } },
            dismissButton = { TextButton(onClick = { confirmDiscard = false }) { Text("Keep editing") } })
        return
    }

    if (profileMode) {
        val posts=media.rows
        val postLoading = posts?.loadState?.refresh is LoadState.Loading
        val postError = posts?.loadState?.refresh is LoadState.Error
        MobsterProfileMediaGrid(accountId, media.grid, emptyList(), modifier = Modifier.fillMaxSize(),
            pagedPosts = posts,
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
                            when (field) {
                                "publishedCount" -> media.select(MobsterProfileTab.Posts)
                                "followerCount" -> collection = "followers"
                                else -> collection = "following"
                            }
                        }) {
                        FilledTonalButton(onClick = { openEditor() }, enabled = profile != null && !loading) { Text("Edit profile") }
                        FilledTonalButton(onClick = { collection = "uploads" }) { Text("Upload video") }
                    }
                    if ((loading && profile == null) || (postLoading && (posts?.itemCount ?: 0) == 0)) LinearProgressIndicator(Modifier.fillMaxWidth())
                    if (failed || postError) {
                        Text(if (failed) "Could not load your profile." else "Could not load this tab.", color = MaterialTheme.colorScheme.error)
                        TextButton(onClick = { revision++ }) { Text("Retry") }
                    }
                    MobsterProfileTabs(media)
                    if (!postLoading && (posts?.itemCount ?: 0) == 0 && !postError) Text("No "+media.tab.label.lowercase()+" yet.",
                        color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
            },
            footer = if (posts?.loadState?.append is LoadState.Error) ({
                TextButton(onClick = { posts?.retry() }) { Text("Retry loading media") }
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
            if (loading && profile == null) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (failed) TextButton(onClick = { revision++ }) { Text("Could not load profile · Retry") }
            NativeMeDestination(Icons.Outlined.History, "History", onOpenHistory)
            NativeMeDestination(Icons.Outlined.Download, "Downloads", onOpenDownloads)
            NativeMeDestination(Icons.Outlined.BookmarkBorder, "Watch later") { collection = "saved" }
            NativeMeDestination(Icons.Outlined.PlaylistPlay, "Saved playlists") { collection = "saved-playlists" }
            NativeMeDestination(Icons.Outlined.MusicNote, "Saved music") { collection = "saved-music" }
            NativeMeDestination(Icons.Outlined.Person, "Subscriptions") { collection = "subscriptions" }
            NativeMeDestination(Icons.Outlined.CloudUpload, "My uploads") { collection = "uploads" }
            var showPreferences by remember(profileStamp) { mutableStateOf(false) }
            NativeMeDestination(Icons.Outlined.Tune, if (showPreferences) "Fewer account options" else "More account options") {
                showPreferences = !showPreferences
            }
            if (showPreferences) {
                NativeMeDestination(Icons.Outlined.PersonSearch, "Find people") { collection = "account-search" }
                NativeMeDestination(Icons.Outlined.Forum, "My posts") { media.select(MobsterProfileTab.Posts); profileMode = true }
                NativeMeDestination(Icons.Outlined.Groups, "Followers") { collection = "followers" }
                NativeMeDestination(Icons.Outlined.Person, "Following") { collection = "following" }
                NativeMeDestination(Icons.Outlined.ThumbUp, "Liked videos") { collection = "liked" }
                NativeMeDestination(Icons.Outlined.ThumbDown, "Disliked videos") { collection = "disliked" }
                if(MobsterSocial.privateAccounts) NativeMeDestination(Icons.Outlined.Lock,"Account privacy") { collection="privacy" }
                NativeMeDestination(Icons.Outlined.AlternateEmail, "Mentions") { collection = "mentions" }
                NativeMeDestination(Icons.Outlined.Block, "Blocked accounts") { collection = "blocked" }
                NativeMeDestination(Icons.Outlined.VisibilityOff, "Hidden creators") { collection = "hidden-creators" }
                NativeMeDestination(Icons.Outlined.Notifications, "Notifications") { collection = "notifications" }
                NativeMeDestination(Icons.Outlined.Security, "Account status") { collection = "account-status" }
                NativeMeDestination(Icons.Outlined.Security, "Rights claims") { collection = "rights-claims" }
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
