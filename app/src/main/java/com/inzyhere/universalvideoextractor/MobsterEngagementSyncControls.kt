package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
internal fun MobsterEngagementSyncControls(owner: String) {
    val scope = rememberCoroutineScope()
    var state by remember(owner) { mutableStateOf<MobsterEngagementSync.State?>(null) }
    var baseline by remember(owner) { mutableStateOf<Pair<Long, Long>?>(null) }
    var busy by remember(owner) { mutableStateOf(false) }
    var message by remember(owner) { mutableStateOf("") }
    var confirm by remember(owner) { mutableStateOf<String?>(null) }

    fun run(action: suspend () -> Unit) {
        if (busy || MobsterSession.accountId.value != owner) return
        busy = true
        message = ""
        scope.launch {
            try { action() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (error: AccountError) {
                baseline = null
                state = null
                message = if (error.status == 409)
                    "Cloud data changed. Check status and load the latest copy before uploading."
                    else "Cloud sync unavailable. Check status and retry."
            }
            catch (_: Exception) {
                baseline = null
                message = "Cloud operation could not be confirmed. Check status and retry."
            } finally { busy = false }
        }
    }

    fun checkStatus() = run {
        baseline = null
        state = MobsterEngagementSync.read(owner)
        message = "Cloud status updated."
    }

    MobsterGlassSurface(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.fillMaxWidth().padding(MobsterSpacing.md),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Recommendations across devices", style = MaterialTheme.typography.titleSmall)
            Text("Optional manual sync of recent searches, viewing and feedback to your Mobster account. Up to 200 events (32 KiB). Separate from local storage.",
                style = MaterialTheme.typography.bodySmall)
            val current = state
            Text(when (current?.enabled) {
                true -> "Cloud sync enabled"
                false -> "Cloud sync disabled"
                null -> "Cloud status not checked"
            }, style = MaterialTheme.typography.bodyMedium)
            OutlinedButton(enabled = !busy, onClick = { checkStatus() }) { Text("Check cloud status") }
            if (current != null) {
                if (!current.enabled) {
                    Button(enabled = !busy, onClick = { confirm = "enable" }) { Text("Enable cloud sync") }
                } else {
                    OutlinedButton(enabled = !busy, onClick = { confirm = "load" }) { Text("Load cloud copy") }
                    Button(enabled = !busy && baseline != null, onClick = { confirm = "upload" }) {
                        Text("Upload recent signals")
                    }
                    Text("Load the cloud copy before uploading from this device. Uploads replace the cloud copy; they do not merge automatically.",
                        style = MaterialTheme.typography.bodySmall)
                    TextButton(enabled = !busy, onClick = { confirm = "clear" }) { Text("Clear cloud signals") }
                    TextButton(enabled = !busy, onClick = { confirm = "disable" }) { Text("Disable and delete cloud data") }
                }
            }
            if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (message.isNotBlank()) Text(message, style = MaterialTheme.typography.bodySmall)
        }
    }
    confirm?.let { operation ->
        val description = when (operation) {
            "enable" -> "Allow Mobster to store your recent recommendation signals in your account. Nothing is uploaded until you choose Upload."
            "load" -> "Replace this device’s recommendation signals with the latest cloud copy. Local-only signals will be lost."
            "upload" -> "Replace the cloud copy with this device’s recent signals, including search terms and video URLs."
            "clear" -> "Delete the cloud copy and clear this device’s recommendation signals. Other devices must reload before uploading."
            else -> "Turn off sync and delete the cloud copy. Local signals are retained."
        }
        AlertDialog(onDismissRequest = { confirm = null }, title = { Text("Recommendation sync") },
            text = { Text(description) }, confirmButton = {
                TextButton(onClick = {
                    confirm = null
                    run {
                        val before = state ?: return@run
                        when (operation) {
                            "enable" -> {
                                val enabled = MobsterEngagementSync.action(owner, "enable", before.revision)
                                state = enabled
                                // Only first-ever consent can seed the original local data.
                                baseline = if (before.revision == 0L)
                                    MobsterNativeEngagement.versions(owner)?.let { enabled.revision to it.second }
                                    else null
                                message = "Enabled. No data uploaded."
                            }
                            "load" -> {
                                val version = MobsterNativeEngagement.versions(owner) ?: return@run
                                val fresh = MobsterEngagementSync.read(owner)
                                state = fresh
                                baseline = null
                                if (!fresh.enabled) {
                                    message = "Cloud sync was disabled."
                                } else if (MobsterNativeEngagement.restoreCloud(owner, version.first, fresh.events)) {
                                    baseline = MobsterNativeEngagement.versions(owner)?.let { fresh.revision to it.second }
                                    message = "Cloud copy loaded."
                                } else message = "Local signals changed during loading. Try again."
                            }
                            "upload" -> {
                                val base = baseline ?: return@run
                                val version = MobsterNativeEngagement.versions(owner) ?: return@run
                                if (version.second != base.second) {
                                    baseline = null
                                    message = "Local data was cleared or replaced. Load cloud status before uploading."
                                    return@run
                                }
                                val snapshot = MobsterEngagementSync.snapshot(owner)
                                if (MobsterNativeEngagement.versions(owner)?.second != base.second) {
                                    baseline = null
                                    message = "Local data changed. Reload before uploading."
                                    return@run
                                }
                                val updated = MobsterEngagementSync.action(owner, "replace", base.first, snapshot)
                                state = updated
                                baseline = updated.revision to base.second
                                message = "Cloud copy updated."
                            }
                            "clear", "disable" -> {
                                state = MobsterEngagementSync.action(owner, operation)
                                baseline = null
                                if (operation == "clear") {
                                    val ok = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                                        MobsterNativeEngagement.clearLocalSignals(owner)
                                    }
                                    message = if (ok) "Cloud and local signals cleared."
                                        else "Cloud cleared; local cache cleanup failed."
                                } else message = "Cloud sync disabled and cloud copy deleted."
                            }
                        }
                    }
                }) { Text("Confirm") }
            }, dismissButton = { TextButton(onClick = { confirm = null }) { Text("Cancel") } })
    }
}
