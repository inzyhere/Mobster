package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

/** A creation action, not a feed destination or a new upload backend. */
internal enum class MobsterCreateMode(val label: String, val mimeTypes: List<String> = emptyList()) {
    VIDEO("Upload video / Shorts", listOf("video/mp4", "video/webm")),
    PHOTO("Upload photo", listOf("image/jpeg", "image/png", "image/gif", "image/webp")),
    AUDIO("Upload audio", listOf("audio/mpeg", "audio/mp3")),
    POST("Create post"),
    LIVE("Go live")
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterCreateSheet(onDismiss: () -> Unit, onWatchLive: () -> Unit,
                                onSelect: (MobsterCreateMode) -> Unit) {
    ModalBottomSheet(onDismissRequest = onDismiss) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
            Text("Create", style = MaterialTheme.typography.titleLarge,
                modifier = Modifier.padding(bottom = 8.dp))
            MobsterCreateMode.entries.forEach { mode ->
                val icon = when (mode) {
                    MobsterCreateMode.VIDEO -> Icons.Outlined.SmartDisplay
                    MobsterCreateMode.PHOTO -> Icons.Outlined.Image
                    MobsterCreateMode.AUDIO -> Icons.Outlined.MusicNote
                    MobsterCreateMode.POST -> Icons.Outlined.Edit
                    MobsterCreateMode.LIVE -> Icons.Outlined.LiveTv
                }
                MobsterListRow(icon, mode.label, onClick = { onSelect(mode) })
            }
            // Temporary entry until the unified Community feed replaces the globe.
            MobsterListRow(Icons.Outlined.LiveTv, "Watch live", onClick = onWatchLive)
            Spacer(Modifier.height(16.dp))
        }
    }
}

@Composable
internal fun MobsterCreateScreen(owner: String, mode: MobsterCreateMode, onBack: () -> Unit) {
    when (mode) {
        MobsterCreateMode.POST -> MobsterNativeCommunityScreen(owner, onBack = onBack,
            startComposing = true)
        MobsterCreateMode.LIVE -> Column(Modifier.fillMaxSize().padding(MobsterSpacing.md)) {
            Row(Modifier.fillMaxWidth()) {
                MobsterBackAction(onBack)
                Text("Live studio", style = MaterialTheme.typography.titleLarge,
                    modifier = Modifier.padding(top = 10.dp))
            }
            MobsterLiveStudio(owner, Modifier.weight(1f))
        }
        else -> MobsterNativeUploadsScreen(owner, onBack = onBack, createMode = mode)
    }
}
