package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp

@Composable
internal fun MobsterHiddenCreatorsScreen(owner: String, onBack: () -> Unit) {
    val context = LocalContext.current
    val revision by MobsterCreatorSuppression.changes.collectAsState()
    val keys = remember(owner, revision) { MobsterCreatorSuppression.cached(context, owner).sorted() }
    var attempt by remember(owner) { mutableIntStateOf(0) }
    var loading by remember(owner) { mutableStateOf(true) }
    var failed by remember(owner) { mutableStateOf(false) }
    LaunchedEffect(owner, attempt) {
        loading = true
        failed = !MobsterCreatorSuppression.refresh(context, owner)
        loading = false
    }
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        MobsterV3SocialHeader("Hidden creators", onBack)
        if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (failed) Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Could not sync preferences.", Modifier.weight(1f))
            TextButton(onClick = { attempt++ }) { Text("Retry") }
        }
        if (keys.isEmpty() && !loading) Text("No hidden creators.")
        LazyColumn(Modifier.weight(1f)) {
            items(keys, key = { it }) { key ->
                Row(Modifier.fillMaxWidth().padding(vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        val raw = key.substringAfter(':')
                        val label = if (raw.startsWith("@id:")) runCatching {
                            raw.removePrefix("@id:").chunked(2).map { it.toInt(16).toByte() }
                                .toByteArray().toString(Charsets.UTF_8)
                        }.getOrDefault(raw) else raw
                        Text(label, style = MaterialTheme.typography.bodyLarge)
                        Text("Hidden from recommendations · " + key.substringBefore(':'),
                            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    TextButton(onClick = { MobsterCreatorSuppression.restore(context, owner, key) }) {
                        Text("Restore")
                    }
                }
            }
        }
    }
}
