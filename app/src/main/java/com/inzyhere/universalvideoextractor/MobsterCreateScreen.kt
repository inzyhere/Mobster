package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.clickable
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import kotlinx.coroutines.CancellationException
import org.json.JSONObject
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

/** A creation action, not a feed destination or a new upload backend. */
internal enum class MobsterCreateMode(val label: String, val mimeTypes: List<String> = emptyList()) {
    VIDEO("Upload video / Shorts", listOf("video/*", "audio/*")),
    PHOTO("Upload photo", listOf("image/jpeg", "image/png", "image/gif", "image/webp")),
    AUDIO("Upload audio", listOf("video/*", "audio/*")),
    POST("Create post"),
    STORY("Story"),
    LIVE("Go live")
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterCreateSheet(onDismiss: () -> Unit, onSelect: (MobsterCreateMode) -> Unit) {
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        shape = RoundedCornerShape(topStart = 26.dp, topEnd = 26.dp),
        containerColor = MaterialTheme.colorScheme.surface.copy(alpha = .985f),
        contentColor = MaterialTheme.colorScheme.onSurface,
        tonalElevation = 0.dp,
    ) {
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 4.dp)) {
            Text("Create", style = MaterialTheme.typography.titleLarge,
                modifier = Modifier.padding(start = 16.dp, bottom = 8.dp))
            MobsterCreateMode.entries.filter { it!=MobsterCreateMode.STORY || MobsterSocial.upload }.forEach { mode ->
                val icon = when (mode) {
                    MobsterCreateMode.VIDEO -> Icons.Outlined.SmartDisplay
                    MobsterCreateMode.PHOTO -> Icons.Outlined.Image
                    MobsterCreateMode.AUDIO -> Icons.Outlined.MusicNote
                    MobsterCreateMode.STORY -> Icons.Outlined.AddCircleOutline
                    MobsterCreateMode.POST -> Icons.Outlined.Edit
                    MobsterCreateMode.LIVE -> Icons.Outlined.LiveTv
                }
                val title = when (mode) {
                    MobsterCreateMode.VIDEO -> "Video"
                    MobsterCreateMode.PHOTO -> "Photo"
                    MobsterCreateMode.AUDIO -> "Audio"
                    MobsterCreateMode.STORY -> "Story"
                    MobsterCreateMode.POST -> "Post"
                    MobsterCreateMode.LIVE -> "Go live"
                }
                ListItem(
                    headlineContent = { Text(title) },
                    leadingContent = { Icon(icon, null, Modifier.size(24.dp)) },
                    modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp)
                        .clickable(onClick = { onSelect(mode) }),
                    colors = ListItemDefaults.colors(containerColor = androidx.compose.ui.graphics.Color.Transparent),
                )
            }
            Spacer(Modifier.height(16.dp))
        }
    }
}

@Composable
internal fun MobsterCreateScreen(owner: String, mode: MobsterCreateMode, onBack: () -> Unit) {
    when (mode) {
        MobsterCreateMode.STORY -> MobsterStoryEditor(owner,onBack)
        MobsterCreateMode.POST, MobsterCreateMode.PHOTO -> MobsterNativeCommunityScreen(
            owner, onBack = onBack, startComposing = true, startGallery = mode == MobsterCreateMode.PHOTO)
        MobsterCreateMode.LIVE -> Column(Modifier.fillMaxSize()) {
            CreationHeader("Live studio", onBack, close = true)
            MobsterLiveStudio(owner, Modifier.weight(1f))
        }
        else -> MobsterNativeUploadsScreen(owner, onBack = onBack, createMode = mode)
    }
}

/** One task header for creation and storage routes. */
@Composable
internal fun CreationHeader(
    title: String,
    onBack: () -> Unit,
    close: Boolean = false,
    enabled: Boolean = true,
    action: (@Composable () -> Unit)? = null,
) {
    MobsterNativeTopBar(title = title, onBack = onBack, close = close, backEnabled = enabled) {
        action?.invoke()
    }
}

/** Render the actual account identity only; never supply illustration handles. */
@Composable
internal fun CreationCreatorIdentity(owner: String, modifier: Modifier = Modifier) {
    val currentOwner by MobsterSession.accountId.collectAsState()
    var profile by remember(owner) { mutableStateOf<JSONObject?>(null) }
    LaunchedEffect(owner, currentOwner) {
        profile = null
        if (currentOwner == owner) try {
            val response = MobsterSession.authenticated("GET", "/me/profile", expectedId = owner)
            if (MobsterSession.accountId.value == owner) profile = response
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { /* Show neutral identity fallback, not a fake profile. */ }
    }
    if (currentOwner == owner) {
        Row(modifier.fillMaxWidth().heightIn(min = 64.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            MobsterProfileAvatar(owner, profile?.optString("avatarAssetId")?.takeIf { it.isNotBlank() && it != "null" })
            Column(Modifier.weight(1f)) {
                Text(profile?.optString("displayName")?.takeIf { it.isNotBlank() && it != "null" } ?: "Your account",
                    style = MaterialTheme.typography.titleMedium)
                profile?.optString("username")?.takeIf { it.isNotBlank() && it != "null" }
                    ?.let { Text("@$it", style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant) }
            }
        }
    }
}
