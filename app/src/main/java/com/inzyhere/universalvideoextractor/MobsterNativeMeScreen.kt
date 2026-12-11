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
    var collection by remember(accountId) { mutableStateOf<String?>(null) }
    collection?.let { kind ->
        BackHandler { collection = null }
        key(kind) {
            MobsterNativeLibraryScreen(accountId, kind, onBack = { collection = null })
        }
        return
    }
    var profile by remember(accountId) { mutableStateOf<JSONObject?>(null) }
    var loading by remember(accountId) { mutableStateOf(true) }
    var failed by remember(accountId) { mutableStateOf(false) }
    var revision by remember(accountId) { mutableIntStateOf(0) }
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
                    Surface(shape = CircleShape, color = MaterialTheme.colorScheme.surfaceVariant,
                        modifier = Modifier.size(54.dp)) {
                        Box(contentAlignment = Alignment.Center) {
                            Icon(Icons.Outlined.Person, contentDescription = null, modifier = Modifier.size(28.dp))
                        }
                    }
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
                if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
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
        OutlinedButton(onClick = onOpenSettings, modifier = Modifier.fillMaxWidth()) {
            Icon(Icons.Outlined.Settings, contentDescription = null)
            Spacer(Modifier.width(8.dp))
            Text("Settings")
        }
    }
}
