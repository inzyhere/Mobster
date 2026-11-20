package com.inzyhere.universalvideoextractor

import android.content.Intent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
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
            if (result.resultCode != android.app.Activity.RESULT_OK) {
                signingIn = false
                Toast.makeText(context, "Google sign-in was cancelled.", Toast.LENGTH_SHORT).show()
            } else {
                try {
                    val account = MobsterFirebaseAuth.completeGoogleSignIn(context, result.data)
                    signedInUser = account
                    displayName = account.displayName?.takeIf { it.isNotBlank() } ?: displayName
                    preferences.edit().putString("display_name", displayName).apply()
                    Toast.makeText(context, "Mobster account connected.", Toast.LENGTH_SHORT).show()
                } catch (error: Exception) {
                    val detail = error.toString()
                    val message = when {
                        error is NoCredentialException ->
                            "No Google account is available on this device. Add one in Android Settings, then try again."
                        detail.contains("Account reauth failed", ignoreCase = true) ||
                            detail.contains("status code: 16", ignoreCase = true) ||
                            detail.contains("error code 16", ignoreCase = true) ->
                            "Google couldn't refresh this account. Update Google Play services and the Google app, then retry."
                        else -> error.localizedMessage ?: "Google sign-in failed. Please try again."
                    }
                    Toast.makeText(context, message, Toast.LENGTH_LONG).show()
                } finally {
                    signingIn = false
                }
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
