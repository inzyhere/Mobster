package com.inzyhere.universalvideoextractor

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import android.content.Intent
import android.content.Context
import android.content.ContextWrapper
import android.app.Activity
import androidx.activity.result.IntentSenderRequest
import com.google.android.gms.auth.api.identity.AuthorizationRequest
import com.google.android.gms.auth.api.identity.RevokeAccessRequest
import com.google.android.gms.auth.api.identity.Identity
import com.google.android.gms.common.api.Scope
import android.widget.Toast
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.DisposableEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.FirebaseUser
import com.google.firebase.functions.FirebaseFunctions
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await

@Composable
fun MeScreen(
    onOpenHistory: () -> Unit,
    onOpenDownloads: () -> Unit
) {
    val context = LocalContext.current
    var saved by remember { mutableStateOf(FeedEngagement.savedEntries(context)) }
    var liked by remember { mutableStateOf(FeedEngagement.likedEntries(context)) }
    val preferences = remember { context.getSharedPreferences("mobster_profile", 0) }
    var displayName by remember { mutableStateOf(preferences.getString("display_name", "Mobster user") ?: "Mobster user") }
    var showEditName by remember { mutableStateOf(false) }
    var nameDraft by remember { mutableStateOf(displayName) }
    var signedInUser by remember { mutableStateOf(MobsterFirebaseAuth.currentUser()) }
    var signingIn by remember { mutableStateOf(false) }
    var isAdmin by remember { mutableStateOf(false) }
    var provisioningAdmin by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    val googleSignInLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        scope.launch {
            try {
                // Google Play Services can return useful account data with a non-OK
                // activity result. Always inspect the sign-in Intent; resultCode alone
                // is not proof that the user cancelled the account picker.
                val account = MobsterFirebaseAuth.completeGoogleSignIn(context, result.data)
                signedInUser = account
                displayName = account.displayName?.takeIf { it.isNotBlank() } ?: displayName
                preferences.edit().putString("display_name", displayName).apply()
                Toast.makeText(context, "Mobster account connected.", Toast.LENGTH_SHORT).show()
            } catch (error: Exception) {
                val detail = error.toString()
                val message = when {
                    detail.contains("Account reauth failed", ignoreCase = true) ||
                        detail.contains("status code: 16", ignoreCase = true) ||
                        detail.contains("error code 16", ignoreCase = true) ||
                        detail.contains("reauthentication was declined", ignoreCase = true) ->
                        "Google couldn't refresh this account. Unlock it in Android Settings, then retry."
                    else -> error.localizedMessage ?: "Google sign-in failed. Please try again."
                }
                Toast.makeText(context, message, Toast.LENGTH_LONG).show()
            } finally {
                signingIn = false
            }
        }
    }

    DisposableEffect(Unit) {
        val auth = FirebaseAuth.getInstance()
        val listener = FirebaseAuth.AuthStateListener { signedInUser = it.currentUser }
        auth.addAuthStateListener(listener)
        onDispose { auth.removeAuthStateListener(listener) }
    }

    LaunchedEffect(signedInUser?.uid) {
        val user = signedInUser
        isAdmin = false
        if (user != null) {
            isAdmin = runCatching { user.getIdToken(false).await().claims["admin"] as? Boolean == true }.getOrDefault(false)
            runCatching { MobsterFirebaseAuth.syncLocalLibrary(context, user) }
        }
    }

    LaunchedEffect(Unit) {
        saved = FeedEngagement.savedEntries(context)
        liked = FeedEngagement.likedEntries(context)
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 20.dp, end = 20.dp, top = 24.dp, bottom = 28.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        item {
            Text("Me", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(4.dp))
            Text("Your Mobster library and account", color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        item {
            Card(
                shape = RoundedCornerShape(24.dp),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerHigh),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                        Surface(shape = CircleShape, color = MaterialTheme.colorScheme.primaryContainer, modifier = Modifier.size(58.dp)) {
                            Box(contentAlignment = Alignment.Center) {
                                Icon(Icons.Outlined.Person, null, tint = MaterialTheme.colorScheme.onPrimaryContainer, modifier = Modifier.size(30.dp))
                            }
                        }
                        Column(Modifier.weight(1f)) {
                            Text(signedInUser?.displayName?.takeIf { it.isNotBlank() } ?: displayName, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
                            Text(signedInUser?.email ?: "Guest profile • This device", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        IconButton(onClick = { nameDraft = displayName; showEditName = true }) {
                            Icon(Icons.Outlined.Edit, contentDescription = "Edit profile name")
                        }
                    }
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Icon(Icons.Outlined.AccountCircle, tint = MaterialTheme.colorScheme.primary, contentDescription = null)
                        Column(Modifier.weight(1f)) {
                            Text("Google account", fontWeight = FontWeight.Medium)
                            Text(signedInUser?.email ?: "Not connected", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Text(if (signedInUser != null) "Connected" else "Guest", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    if (signedInUser == null) {
                        Button(
                            onClick = {
                                runCatching { MobsterFirebaseAuth.googleSignInIntent(context) }
                                    .onSuccess { intent ->
                                        signingIn = true
                                        googleSignInLauncher.launch(intent)
                                    }
                                    .onFailure { error ->
                                        Toast.makeText(context, error.localizedMessage ?: "Unable to start Google sign-in.", Toast.LENGTH_LONG).show()
                                    }
                            },
                            enabled = !signingIn,
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            if (signingIn) {
                                CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                                Spacer(Modifier.width(10.dp))
                            }
                            Text(if (signingIn) "Connecting…" else "Continue with Google")
                        }
                    } else {
                        OutlinedButton(
                            onClick = {
                                scope.launch {
                                    MobsterFirebaseAuth.signOut(context)
                                    signedInUser = null
                                    Toast.makeText(context, "Signed out of Mobster.", Toast.LENGTH_SHORT).show()
                                }
                            },
                            modifier = Modifier.fillMaxWidth()
                        ) { Text("Sign out") }
                    }
                    Text(
                        if (signedInUser == null)
                            "New to Mobster? Continue with Google creates your account automatically. Returning users are signed in to the same account. Your Watch Later library and profile then sync across devices."
                        else
                            "Your Mobster profile and saved videos are linked to this Google account. YouTube access is a separate optional connection.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
        }
        item { YouTubeAccountSection() }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                StatTile("Saved", saved.size.toString(), Modifier.weight(1f))
                StatTile("Liked", liked.size.toString(), Modifier.weight(1f))
                StatTile("Downloads", "Open", Modifier.weight(1f), onClick = onOpenDownloads)
            }
        }
        item {
            Text("Your library", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
        }
        item {
            LibraryAction(Icons.Outlined.Bookmark, "Watch later", "${saved.size} saved videos", onClick = { Toast.makeText(context, "Your Watch Later videos are listed below.", Toast.LENGTH_SHORT).show() })
        }
        item {
            LibraryAction(Icons.Outlined.History, "Watch history", "Recently watched videos", onClick = onOpenHistory)
        }
        item {
            LibraryAction(Icons.Outlined.ThumbUp, "Liked videos", "${liked.size} videos", onClick = {
                Toast.makeText(context, "Liked videos: ${liked.size}", Toast.LENGTH_SHORT).show()
            })
        }
        item {
            Text("Watch later", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
        }
        if (saved.isEmpty()) {
            item {
                Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow), shape = RoundedCornerShape(18.dp)) {
                    Column(Modifier.fillMaxWidth().padding(22.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                        Icon(Icons.Outlined.BookmarkBorder, null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(30.dp))
                        Spacer(Modifier.height(8.dp))
                        Text("Nothing saved yet", fontWeight = FontWeight.Medium)
                        Text("Tap the bookmark on a video to keep it here.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        } else {
            items(saved, key = { it.url }) { entry ->
                Card(
                    modifier = Modifier.fillMaxWidth().clickable {
                        context.startActivity(Intent(context, BrowserActivity::class.java).putExtra(BrowserActivity.EXTRA_START_URL, entry.url))
                    },
                    shape = RoundedCornerShape(16.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow)
                ) {
                    Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Surface(shape = RoundedCornerShape(12.dp), color = MaterialTheme.colorScheme.secondaryContainer, modifier = Modifier.size(48.dp)) {
                            Box(contentAlignment = Alignment.Center) { Icon(Icons.Outlined.PlayArrow, null, tint = MaterialTheme.colorScheme.onSecondaryContainer) }
                        }
                        Column(Modifier.weight(1f)) {
                            Text(entry.title, maxLines = 2, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.Medium)
                            Text(entry.uploader.ifBlank { entry.platform }, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        IconButton(onClick = {
                            FeedEngagement.removeSaved(context, entry.url)
                            saved = FeedEngagement.savedEntries(context)
                        }) { Icon(Icons.Outlined.BookmarkRemove, contentDescription = "Remove from Watch later") }
                    }
                }
            }
        }
        item {
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow), shape = RoundedCornerShape(18.dp)) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Admin access", fontWeight = FontWeight.SemiBold)
                    Text(if (isAdmin) "Administrator access verified by Firebase." else "Admin access is restricted to the Google account configured by the server. The app cannot grant itself administrator privileges.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    if (signedInUser != null && !isAdmin) {
                        OutlinedButton(
                            onClick = {
                                scope.launch {
                                    provisioningAdmin = true
                                    try {
                                        FirebaseFunctions.getInstance()
                                            .getHttpsCallable("claimMobsterAdmin")
                                            .call()
                                            .await()
                                        signedInUser?.getIdToken(true)?.await()
                                        isAdmin = signedInUser?.getIdToken(false)?.await()?.claims?.get("admin") as? Boolean == true
                                        Toast.makeText(context, if (isAdmin) "Administrator access verified." else "Admin claim was assigned. Reopen Me to refresh access.", Toast.LENGTH_LONG).show()
                                    } catch (error: Exception) {
                                        Toast.makeText(context, error.localizedMessage ?: "This account is not configured as the Mobster administrator, or the admin function is not deployed yet.", Toast.LENGTH_LONG).show()
                                    } finally {
                                        provisioningAdmin = false
                                    }
                                }
                            },
                            enabled = !provisioningAdmin,
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            if (provisioningAdmin) {
                                CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp)
                                Spacer(Modifier.width(8.dp))
                            }
                            Text(if (provisioningAdmin) "Verifying account…" else "Verify administrator access")
                        }
                    }
                }
            }
        }
    }

    if (showEditName) {
        AlertDialog(
            onDismissRequest = { showEditName = false },
            title = { Text("Edit profile") },
            text = {
                OutlinedTextField(
                    value = nameDraft,
                    onValueChange = { nameDraft = it.take(40) },
                    singleLine = true,
                    label = { Text("Display name") }
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    val clean = nameDraft.trim().ifBlank { "Mobster user" }
                    displayName = clean
                    preferences.edit().putString("display_name", clean).apply()
                    showEditName = false
                }) { Text("Save") }
            },
            dismissButton = { TextButton(onClick = { showEditName = false }) { Text("Cancel") } }
        )
    }
}

@Composable
private fun StatTile(label: String, value: String, modifier: Modifier = Modifier, onClick: (() -> Unit)? = null) {
    Card(
        modifier = modifier.then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow)
    ) {
        Column(Modifier.padding(vertical = 14.dp, horizontal = 12.dp)) {
            Text(value, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            Text(label, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun LibraryAction(icon: androidx.compose.ui.graphics.vector.ImageVector, title: String, subtitle: String, onClick: () -> Unit) {
    Surface(
        modifier = Modifier.fillMaxWidth().clickable(onClick = onClick),
        color = MaterialTheme.colorScheme.surfaceContainerLow,
        shape = RoundedCornerShape(16.dp)
    ) {
        Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
            Icon(icon, null, tint = MaterialTheme.colorScheme.primary)
            Column(Modifier.weight(1f)) {
                Text(title, fontWeight = FontWeight.Medium)
                Text(subtitle, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Icon(Icons.Outlined.ChevronRight, null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}


private tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}

@Composable
private fun YouTubeAccountSection() {
    val context = LocalContext.current
    val activity = context.findActivity()
    val scope = rememberCoroutineScope()
    var loading by remember { mutableStateOf(false) }
    var accessToken by remember { mutableStateOf<String?>(null) }
    var snapshot by remember { mutableStateOf<YouTubeAccountSnapshot?>(null) }
    var selectedPlaylist by remember { mutableStateOf<YouTubePlaylistSummary?>(null) }
    var playlistVideos by remember { mutableStateOf<List<YouTubePlaylistVideo>>(emptyList()) }
    var videoIdDraft by remember { mutableStateOf("") }
    var newPlaylistTitle by remember { mutableStateOf("") }
    var showCreatePlaylist by remember { mutableStateOf(false) }
    var playlistToDelete by remember { mutableStateOf<YouTubePlaylistSummary?>(null) }
    var errorMessage by remember { mutableStateOf<String?>(null) }

    fun refreshAccount(token: String) {
        scope.launch {
            loading = true
            errorMessage = null
            try {
                val loadedAccount = YouTubeAccountClient.loadAccount(token)
                snapshot = loadedAccount
                YouTubeAccountClient.saveRecommendationProfile(context, loadedAccount)
                val selectedId = selectedPlaylist?.id
                if (selectedId != null) {
                    selectedPlaylist = snapshot?.playlists?.firstOrNull { it.id == selectedId }
                    if (selectedPlaylist != null) {
                        playlistVideos = YouTubeAccountClient.loadPlaylistVideos(token, selectedId)
                    } else {
                        playlistVideos = emptyList()
                    }
                }
            } catch (error: Exception) {
                errorMessage = error.localizedMessage ?: "Unable to load YouTube account data."
            } finally {
                loading = false
            }
        }
    }

    fun selectPlaylist(playlist: YouTubePlaylistSummary) {
        val token = accessToken ?: return
        selectedPlaylist = playlist
        scope.launch {
            loading = true
            errorMessage = null
            try {
                playlistVideos = YouTubeAccountClient.loadPlaylistVideos(token, playlist.id)
            } catch (error: Exception) {
                errorMessage = error.localizedMessage ?: "Unable to load this playlist."
            } finally {
                loading = false
            }
        }
    }

    fun acceptYouTubeAuthorization(token: String?, grantedScopes: List<String>) {
        val requiredScopes = setOf(
            YouTubeAccountClient.READ_ONLY_SCOPE,
            YouTubeAccountClient.PLAYLIST_WRITE_SCOPE
        )
        val missingScopes = requiredScopes - grantedScopes.toSet()
        if (token.isNullOrBlank()) {
            loading = false
            errorMessage = "Google did not return a YouTube access token. Try connecting again."
            return
        }
        if (missingScopes.isNotEmpty()) {
            accessToken = null
            snapshot = null
            loading = false
            val missingLabels = missingScopes.joinToString { scope ->
                if (scope == YouTubeAccountClient.READ_ONLY_SCOPE) "YouTube read access" else "playlist editing access"
            }
            errorMessage = "Google did not grant $missingLabels. Mobster cannot continue until you approve the requested YouTube permissions. Reconnect and review the consent screen."
            return
        }
        accessToken = token
        refreshAccount(token)
    }

    val authorizationLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartIntentSenderForResult()
    ) { result ->
        try {
            val authorization = Identity.getAuthorizationClient(context)
                .getAuthorizationResultFromIntent(requireNotNull(result.data) { "Google authorization returned no result." })
            acceptYouTubeAuthorization(authorization.accessToken, authorization.grantedScopes)
        } catch (error: Exception) {
            loading = false
            errorMessage = error.localizedMessage ?: "YouTube authorization was not completed."
        }
    }

    fun connectYouTube() {
        val host = activity
        if (host == null) {
            errorMessage = "YouTube authorization is unavailable from this screen."
            return
        }
        loading = true
        errorMessage = null
        val request = AuthorizationRequest.builder()
            .setRequestedScopes(listOf(
                Scope(YouTubeAccountClient.READ_ONLY_SCOPE),
                Scope(YouTubeAccountClient.PLAYLIST_WRITE_SCOPE)
            ))
            .build()
        Identity.getAuthorizationClient(host).authorize(request)
            .addOnSuccessListener { authorization ->
                if (authorization.hasResolution()) {
                    val pendingIntent = authorization.pendingIntent
                    if (pendingIntent == null) {
                        loading = false
                        errorMessage = "Google did not provide an authorization prompt."
                    } else {
                        authorizationLauncher.launch(
                            IntentSenderRequest.Builder(pendingIntent.intentSender).build()
                        )
                    }
                } else {
                    val token = authorization.accessToken
                    if (token.isNullOrBlank()) {
                        loading = false
                        errorMessage = "Google did not return a YouTube access token."
                    } else {
                        acceptYouTubeAuthorization(token, authorization.grantedScopes)
                    }
                }
            }
            .addOnFailureListener { error ->
                loading = false
                errorMessage = error.localizedMessage ?: "Could not start YouTube authorization."
            }
    }

    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(22.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow)
    ) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Icon(Icons.Outlined.SmartDisplay, null, tint = MaterialTheme.colorScheme.primary)
                Column(Modifier.weight(1f)) {
                    Text("YouTube account", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
                    Text(
                        if (snapshot == null) "Separate from your Mobster Google login"
                        else "Connected • Playlist management access",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
            Button(
                onClick = { connectYouTube() },
                enabled = !loading,
                modifier = Modifier.fillMaxWidth()
            ) {
                if (loading) {
                    CircularProgressIndicator(Modifier.size(17.dp), strokeWidth = 2.dp)
                    Spacer(Modifier.width(9.dp))
                }
                Text(if (loading) "Loading YouTube…" else if (snapshot == null) "Connect YouTube account" else "Refresh YouTube data")
            }
            errorMessage?.let {
                Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
            }
            snapshot?.let { account ->
                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                Text(account.channelTitle, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                Text(
                    "${account.subscriberCount} subscribers • ${account.videoCount} videos • ${account.viewCount} views",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )

                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Your playlists (${account.playlists.size})", modifier = Modifier.weight(1f), fontWeight = FontWeight.SemiBold)
                    TextButton(onClick = { showCreatePlaylist = true }, enabled = !loading) {
                        Icon(Icons.Outlined.Add, null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Create")
                    }
                }
                if (account.playlists.isEmpty()) {
                    Text("No playlists yet. Create one to get started.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                } else {
                    account.playlists.forEach { playlist ->
                        Surface(
                            modifier = Modifier.fillMaxWidth().clickable(enabled = !loading) { selectPlaylist(playlist) },
                            color = if (selectedPlaylist?.id == playlist.id) MaterialTheme.colorScheme.secondaryContainer else MaterialTheme.colorScheme.surfaceContainer,
                            shape = RoundedCornerShape(12.dp)
                        ) {
                            Row(Modifier.padding(horizontal = 12.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Outlined.PlaylistPlay, null, tint = MaterialTheme.colorScheme.primary)
                                Spacer(Modifier.width(8.dp))
                                Column(Modifier.weight(1f)) {
                                    Text(playlist.title, maxLines = 1, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.Medium)
                                    Text("${playlist.videoCount} videos", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                                IconButton(onClick = { playlistToDelete = playlist }, enabled = !loading) {
                                    Icon(Icons.Outlined.DeleteOutline, contentDescription = "Delete ${playlist.title}")
                                }
                            }
                        }
                    }
                }

                selectedPlaylist?.let { playlist ->
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(playlist.title, modifier = Modifier.weight(1f), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                        IconButton(onClick = {
                            selectedPlaylist = null
                            playlistVideos = emptyList()
                        }) { Icon(Icons.Outlined.Close, contentDescription = "Close playlist") }
                    }
                    OutlinedTextField(
                        value = videoIdDraft,
                        onValueChange = { videoIdDraft = it.take(300) },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true,
                        label = { Text("YouTube video link or ID") },
                        placeholder = { Text("Paste a YouTube URL or video ID") }
                    )
                    Button(
                        onClick = {
                            val token = accessToken ?: return@Button
                            scope.launch {
                                loading = true
                                errorMessage = null
                                try {
                                    YouTubeAccountClient.addVideoToPlaylist(token, playlist.id, videoIdDraft)
                                    videoIdDraft = ""
                                    playlistVideos = YouTubeAccountClient.loadPlaylistVideos(token, playlist.id)
                                    snapshot = YouTubeAccountClient.loadAccount(token)
                                    selectedPlaylist = snapshot?.playlists?.firstOrNull { it.id == playlist.id }
                                } catch (error: Exception) {
                                    errorMessage = error.localizedMessage ?: "Could not add this video."
                                } finally {
                                    loading = false
                                }
                            }
                        },
                        enabled = !loading && videoIdDraft.isNotBlank(),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Icon(Icons.Outlined.Add, null)
                        Spacer(Modifier.width(8.dp))
                        Text("Add video to playlist")
                    }
                    if (playlistVideos.isEmpty()) {
                        Text(if (loading) "Loading playlist…" else "This playlist is empty.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    } else {
                        playlistVideos.forEach { video ->
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                Icon(Icons.Outlined.PlayCircleOutline, null, tint = MaterialTheme.colorScheme.primary)
                                Column(
                                    Modifier.weight(1f).clickable {
                                        context.startActivity(Intent(context, BrowserActivity::class.java)
                                            .putExtra(BrowserActivity.EXTRA_START_URL, "https://www.youtube.com/watch?v=${video.videoId}"))
                                    }
                                ) {
                                    Text(video.title, maxLines = 2, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.Medium)
                                    Text(video.channelTitle, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                                IconButton(onClick = {
                                    val token = accessToken ?: return@IconButton
                                    scope.launch {
                                        loading = true
                                        errorMessage = null
                                        try {
                                            YouTubeAccountClient.removeVideoFromPlaylist(token, video.playlistItemId)
                                            playlistVideos = YouTubeAccountClient.loadPlaylistVideos(token, playlist.id)
                                            snapshot = YouTubeAccountClient.loadAccount(token)
                                            selectedPlaylist = snapshot?.playlists?.firstOrNull { it.id == playlist.id }
                                        } catch (error: Exception) {
                                            errorMessage = error.localizedMessage ?: "Could not remove this video."
                                        } finally {
                                            loading = false
                                        }
                                    }
                                }, enabled = !loading) {
                                    Icon(Icons.Outlined.RemoveCircleOutline, contentDescription = "Remove video")
                                }
                            }
                        }
                    }
                }

                Text("Subscriptions (${account.subscriptions.size})", fontWeight = FontWeight.SemiBold)
                account.subscriptions.take(8).forEach { channel ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Outlined.Subscriptions, null, tint = MaterialTheme.colorScheme.primary)
                        Spacer(Modifier.width(8.dp))
                        Text(channel.title, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
                Text("Liked videos (${account.likedVideos.size})", fontWeight = FontWeight.SemiBold)
                account.likedVideos.take(8).forEach { video ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Outlined.ThumbUp, null, tint = MaterialTheme.colorScheme.primary)
                        Spacer(Modifier.width(8.dp))
                        Column {
                            Text(video.title, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            Text(video.channelTitle, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
                Text(
                    "Your YouTube likes and subscribed channels now tune recommendations in both Mobster Home and Shorts, including videos found on other platforms. This preference profile stays on this device; Google does not expose private YouTube watch/search history or Watch Later through the supported API.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                OutlinedButton(
                    onClick = {
                        loading = true
                        val revokeRequest = RevokeAccessRequest.builder()
                            .setScopes(listOf(
                                Scope(YouTubeAccountClient.READ_ONLY_SCOPE),
                                Scope(YouTubeAccountClient.PLAYLIST_WRITE_SCOPE)
                            ))
                            .build()
                        Identity.getAuthorizationClient(context).revokeAccess(revokeRequest)
                            .addOnSuccessListener {
                                accessToken = null
                                YouTubeAccountClient.clearRecommendationProfile(context)
                                snapshot = null
                                selectedPlaylist = null
                                playlistVideos = emptyList()
                                errorMessage = null
                                loading = false
                            }
                            .addOnFailureListener { error ->
                                loading = false
                                errorMessage = error.localizedMessage ?: "Could not disconnect YouTube."
                            }
                    },
                    enabled = !loading,
                    modifier = Modifier.fillMaxWidth()
                ) { Text("Disconnect YouTube account") }
            } ?: Text(
                "Connect with Google's YouTube permission to view your channel, playlists, subscriptions and liked videos, and to manage your playlists. Mobster does not store your Google password or OAuth access token.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
    }

    if (showCreatePlaylist) {
        AlertDialog(
            onDismissRequest = { showCreatePlaylist = false },
            title = { Text("Create YouTube playlist") },
            text = {
                OutlinedTextField(
                    value = newPlaylistTitle,
                    onValueChange = { newPlaylistTitle = it.take(150) },
                    singleLine = true,
                    label = { Text("Playlist name") }
                )
            },
            confirmButton = {
                TextButton(
                    enabled = newPlaylistTitle.isNotBlank() && !loading,
                    onClick = {
                        val token = accessToken ?: return@TextButton
                        val title = newPlaylistTitle.trim()
                        scope.launch {
                            loading = true
                            errorMessage = null
                            try {
                                val created = YouTubeAccountClient.createPlaylist(token, title)
                                newPlaylistTitle = ""
                                showCreatePlaylist = false
                                refreshAccount(token)
                                selectedPlaylist = created
                                playlistVideos = emptyList()
                            } catch (error: Exception) {
                                errorMessage = error.localizedMessage ?: "Could not create playlist."
                            } finally {
                                loading = false
                            }
                        }
                    }
                ) { Text("Create") }
            },
            dismissButton = { TextButton(onClick = { showCreatePlaylist = false }) { Text("Cancel") } }
        )
    }

    playlistToDelete?.let { playlist ->
        AlertDialog(
            onDismissRequest = { playlistToDelete = null },
            title = { Text("Delete playlist?") },
            text = { Text("'${playlist.title}' will be deleted from your YouTube account. This cannot be undone.") },
            confirmButton = {
                TextButton(
                    enabled = !loading,
                    onClick = {
                        val token = accessToken ?: return@TextButton
                        scope.launch {
                            loading = true
                            errorMessage = null
                            try {
                                YouTubeAccountClient.deletePlaylist(token, playlist.id)
                                if (selectedPlaylist?.id == playlist.id) {
                                    selectedPlaylist = null
                                    playlistVideos = emptyList()
                                }
                                playlistToDelete = null
                                snapshot = YouTubeAccountClient.loadAccount(token)
                            } catch (error: Exception) {
                                errorMessage = error.localizedMessage ?: "Could not delete playlist."
                            } finally {
                                loading = false
                            }
                        }
                    }
                ) { Text("Delete", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton(onClick = { playlistToDelete = null }) { Text("Cancel") } }
        )
    }
}
