package com.inzyhere.universalvideoextractor

import android.content.Intent
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** Native account home. Never reads the previous Firebase user's private cache. */
@Composable
internal fun MobsterNativeMeScreen(
    accountId: String,
    onOpenHistory: () -> Unit,
    onOpenDownloads: () -> Unit,
    onOpenSettings: () -> Unit
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val persistenceEnabled by MobsterNativeEngagement.persistenceEnabled.collectAsState()
    val persistenceFailed by MobsterNativeEngagement.persistenceFailed.collectAsState()
    var privacyBusy by remember(accountId) { mutableStateOf(false) }
    var privacyMessage by remember(accountId) { mutableStateOf("") }
    var collection by remember(accountId) { mutableStateOf<String?>(null) }
    collection?.let { kind ->
        BackHandler { collection = null }
        key(kind) {
            when (kind) {
                "community" -> MobsterNativeCommunityScreen(accountId, onBack = { collection = null })
                "notifications" -> MobsterNativeNotificationScreen(accountId, onBack = { collection = null })
                "uploads" -> MobsterNativeUploadsScreen(accountId, onBack = { collection = null })
                "moderation" -> MobsterNativeReportQueue(accountId, onBack = { collection = null })
                "account-search" -> MobsterNativeAccountSearch(accountId, onBack = { collection = null })
                "public-profile" -> MobsterNativePublicProfile(accountId, accountId, onBack = { collection = null })
                "followers", "following", "blocked" -> MobsterNativeRelationshipsScreen(
                    accountId, accountId, kind, onBack = { collection = null })
                else -> MobsterNativeLibraryScreen(accountId, kind, onBack = { collection = null })
            }
        }
        return
    }
    var profile by remember(accountId) { mutableStateOf<JSONObject?>(null) }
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
    var chooseAvatar by remember(accountId) { mutableStateOf(false) }
    var avatarBusy by remember(accountId) { mutableStateOf(false) }
    var avatarMessage by remember(accountId) { mutableStateOf("") }
    fun updateAvatar(id: String?) {
        if (avatarBusy || MobsterSession.accountId.value != accountId) return
        avatarBusy = true
        avatarMessage = ""
        scope.launch {
            try {
                MobsterSession.authenticated("POST", "/me/avatar",
                    JSONObject().put("assetId", id ?: JSONObject.NULL), expectedId = accountId)
                if (MobsterSession.accountId.value == accountId) revision++
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { avatarMessage = "Could not confirm profile photo update." }
            finally { avatarBusy = false }
        }
    }
    val manageAccount = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { revision++ }

    LaunchedEffect(accountId, revision) {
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

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.md)
    ) {
        MobsterGlassSurface(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.fillMaxWidth().padding(MobsterSpacing.md),
                verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    MobsterProfileAvatar(accountId, profile?.optString("avatarAssetId")?.takeIf { it != "null" && it.isNotBlank() })
                    Column(Modifier.weight(1f)) {
                        Text(profile?.optString("displayName") ?: "Your Mobster account",
                            style = MaterialTheme.typography.titleMedium)
                        val handle = profile?.optString("username").orEmpty()
                        Text(if (handle.isNotBlank()) "@$handle" else "Mobster account",
                            style = MaterialTheme.typography.bodySmall)
                    }
                    Button(onClick = {
                        manageAccount.launch(Intent(context, MobsterAuthenticationActivity::class.java))
                    }) { Text("Manage") }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    TextButton(enabled = !avatarBusy && !loading, onClick = { chooseAvatar = true }) { Text("Change photo") }
                    if (profile?.optString("avatarAssetId")?.let { it != "null" && it.isNotBlank() } == true)
                        TextButton(enabled = !avatarBusy, onClick = { updateAvatar(null) }) { Text("Remove photo") }
                }
                if (avatarMessage.isNotBlank()) Text(avatarMessage, color = MaterialTheme.colorScheme.error)
                if (chooseAvatar) MobsterNativeAssetPicker(accountId, onDismiss = { chooseAvatar = false },
                    onSelect = { chooseAvatar = false; updateAvatar(it.getString("contentId")) }, avatarOnly = true)
                if (loading || avatarBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (failed) {
                    Text("Couldn’t load your profile.", color = MaterialTheme.colorScheme.error)
                    TextButton(onClick = { revision++ }) { Text("Retry") }
                }
                profile?.let { data ->
                    data.optString("bio").takeIf { it.isNotBlank() }?.let { Text(it) }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
                        listOf("Published" to "publishedCount", "Followers" to "followerCount",
                            "Following" to "followingCount").forEach { (label, field) ->
                            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                                Text(if (data.has(field) && !data.isNull(field)) data.optLong(field).toString() else "—",
                                    style = MaterialTheme.typography.titleMedium)
                                Text(label, style = MaterialTheme.typography.labelSmall)
                            }
                        }
                    }
                }
            }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = { collection = "followers" }, modifier = Modifier.weight(1f)) { Text("Followers") }
            OutlinedButton(onClick = { collection = "following" }, modifier = Modifier.weight(1f)) { Text("Following") }
        }
        OutlinedButton(onClick = { collection = "public-profile" }, modifier = Modifier.fillMaxWidth()) {
            Text("View public profile")
        }
        OutlinedButton(onClick = { collection = "account-search" }, modifier = Modifier.fillMaxWidth()) {
            Text("Find people")
        }
        OutlinedButton(onClick = { collection = "blocked" }, modifier = Modifier.fillMaxWidth()) {
            Text("Blocked accounts")
        }
        OutlinedButton(onClick = { collection = "notifications" }, modifier = Modifier.fillMaxWidth()) {
            Text("Notifications")
        }
        OutlinedButton(onClick = { collection = "uploads" }, modifier = Modifier.fillMaxWidth()) {
            Text("My uploads")
        }
        if (canModerate) TextButton(onClick = { collection = "moderation" }, modifier = Modifier.fillMaxWidth()) {
            Text("Moderation")
        }
        OutlinedButton(onClick = { collection = "community" }, modifier = Modifier.fillMaxWidth()) {
            Text("Community & posts")
        }
        OutlinedButton(onClick = { collection = "saved" }, modifier = Modifier.fillMaxWidth()) {
            Text("Watch later")
        }
        OutlinedButton(onClick = { collection = "liked" }, modifier = Modifier.fillMaxWidth()) {
            Text("Liked videos")
        }
        OutlinedButton(onClick = { collection = "disliked" }, modifier = Modifier.fillMaxWidth()) {
            Text("Disliked videos")
        }
        OutlinedButton(onClick = onOpenHistory, modifier = Modifier.fillMaxWidth()) {
            Text("Watch history")
        }
        OutlinedButton(onClick = onOpenDownloads, modifier = Modifier.fillMaxWidth()) {
            Icon(Icons.Outlined.Download, contentDescription = null)
            Spacer(Modifier.width(8.dp))
            Text("Downloads")
        }
        MobsterGlassSurface(modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.fillMaxWidth().padding(MobsterSpacing.md),
                verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Remember recommendations on this device", style = MaterialTheme.typography.titleSmall)
                        Text("Optional encrypted local cache, up to 512 KiB. Includes recent search and viewing signals. Not uploaded; removed on sign-out.",
                            style = MaterialTheme.typography.bodySmall)
                    }
                    Switch(checked = persistenceEnabled, enabled = !privacyBusy,
                        onCheckedChange = { enabled ->
                            privacyBusy = true
                            privacyMessage = ""
                            scope.launch {
                                try {
                                    val ok = withContext(Dispatchers.IO) {
                                        MobsterNativeEngagement.setPersistence(accountId, enabled)
                                    }
                                    if (!ok) privacyMessage = "Could not update the local privacy setting."
                                } finally { privacyBusy = false }
                            }
                        })
                }
                TextButton(enabled = !privacyBusy, onClick = {
                    privacyBusy = true
                    scope.launch {
                        try {
                            val ok = withContext(Dispatchers.IO) {
                                MobsterNativeEngagement.clearLocalSignals(accountId)
                            }
                            privacyMessage = if (ok) "Local recommendation signals cleared."
                                else "Could not clear the saved cache. Try again."
                        } finally { privacyBusy = false }
                    }
                }) { Text("Clear local recommendation signals") }
                if (persistenceFailed) Text("Local recommendation cache could not be updated.",
                    color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                if (privacyMessage.isNotBlank()) Text(privacyMessage, style = MaterialTheme.typography.bodySmall)
            }
        }
        key(accountId) { MobsterEngagementSyncControls(accountId) }
        OutlinedButton(onClick = onOpenSettings, modifier = Modifier.fillMaxWidth()) {
            Icon(Icons.Outlined.Settings, contentDescription = null)
            Spacer(Modifier.width(8.dp))
            Text("Settings")
        }
    }
}
