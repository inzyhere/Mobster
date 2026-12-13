package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Cloud
import androidx.compose.material.icons.outlined.Shield
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

/** Provider picker. The parent must supply server-confirmed readiness and
 * launch provider-hosted consent. No local "connected" state or fake success.
 * Not mounted in the upload flow until the backend connection API is ready.
 */
internal data class CreatorCloudOption(
    val id: String,
    val name: String,
    val includedStorage: String,
    val connectAvailable: Boolean,
    val connected: Boolean = false,
    val connecting: Boolean = false,
)

@Composable
internal fun MobsterConnectStorageScreen(
    options: List<CreatorCloudOption>,
    onConnect: (String) -> Unit,
    onBack: () -> Unit,
    message: String? = null,
) {
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState())
            .padding(horizontal = MobsterSpacing.md, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onBack) {
                Icon(Icons.AutoMirrored.Outlined.ArrowBack, contentDescription = "Back")
            }
            Text("Connect storage", style = MaterialTheme.typography.headlineSmall)
        }
        Text("Connect your cloud account to upload content on Mobster.",
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        options.forEachIndexed { index, option ->
            if (index > 0) HorizontalDivider()
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Icon(Icons.Outlined.Cloud, contentDescription = null,
                    modifier = Modifier.size(40.dp),
                    tint = MaterialTheme.colorScheme.primary)
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(option.name, style = MaterialTheme.typography.titleMedium)
                    Text(option.includedStorage, style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                OutlinedButton(
                    enabled = option.connectAvailable && !option.connected && !option.connecting,
                    onClick = { onConnect(option.id) },
                ) {
                    Text(when {
                        option.connected -> "Connected"
                        option.connecting -> "Connecting…"
                        !option.connectAvailable -> "Unavailable"
                        else -> "Connect"
                    })
                }
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Icon(Icons.Outlined.Shield, contentDescription = null,
                tint = MaterialTheme.colorScheme.onSurfaceVariant)
            Text("Your files remain in your cloud account.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (!message.isNullOrBlank()) Text(message,
            style = MaterialTheme.typography.bodySmall)
    }
}
