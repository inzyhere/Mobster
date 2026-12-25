package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterNativeQualitySheet(reference: String, onDismiss: () -> Unit,
                                       selectedQuality: Int? = null,
                                       onResolved: (String) -> Unit) {
    val owner by MobsterSession.accountId.collectAsState()
    val initialOwner = remember(reference) { owner }
    val sessionGeneration by MobsterSession.sessionGeneration.collectAsState()
    val initialGeneration = remember(reference) { sessionGeneration }
    fun stillCurrent() = initialOwner != null &&
        MobsterSession.accountId.value == initialOwner &&
        MobsterSession.sessionGeneration.value == initialGeneration
    val scope = rememberCoroutineScope()
    val resolvedCallback by rememberUpdatedState(onResolved)
    var options by remember(reference, initialOwner) { mutableStateOf(emptyList<Int>()) }
    var loading by remember(reference, initialOwner) { mutableStateOf(true) }
    var selecting by remember(reference, initialOwner) { mutableStateOf(false) }
    var error by remember(reference, initialOwner) { mutableStateOf("") }
    var retry by remember(reference, initialOwner) { mutableIntStateOf(0) }

    LaunchedEffect(owner, sessionGeneration) {
        if (!stillCurrent()) onDismiss()
    }
    LaunchedEffect(reference, owner, sessionGeneration, retry) {
        if (!stillCurrent()) return@LaunchedEffect
        loading = true
        error = ""
        try {
            val freshOptions = MobsterCommunityMedia.qualities(reference)
            if (stillCurrent()) options = freshOptions
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { error = "Quality options are temporarily unavailable." }
        finally { loading = false }
    }
    ModalBottomSheet(onDismissRequest = onDismiss,
        containerColor = MaterialTheme.colorScheme.background.copy(alpha = .97f),
        contentColor = MaterialTheme.colorScheme.onBackground) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("Video quality", style = MaterialTheme.typography.titleLarge)
            if (loading || selecting) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (error.isNotEmpty()) {
                Text(error, color = MaterialTheme.colorScheme.error)
                TextButton(onClick = { retry++ }, enabled = !loading && !selecting) { Text("Retry") }
            }
            if (!loading && options.isEmpty() && error.isEmpty()) {
                Text("Only the original quality is available.", style = MaterialTheme.typography.bodySmall)
            }
            (options.filter { it == MobsterCommunityMedia.AUTO_QUALITY } + listOf(0) + options.filter { it > 0 }).forEach { tier ->
                TextButton(enabled = !loading && !selecting && owner == initialOwner &&
                        owner != null && sessionGeneration == initialGeneration,
                    modifier = Modifier.fillMaxWidth(), onClick = {
                    scope.launch {
                        if (!stillCurrent()) return@launch
                        selecting = true
                        error = ""
                        try {
                            val raw = MobsterCommunityMedia.resolvePlayback(reference, tier)
                            val payload = JSONObject(raw)
                            if (!stillCurrent() || (payload.optBoolean("ok") &&
                                payload.optLong("native_session_generation", -1L) != initialGeneration)) return@launch
                            if (payload.optBoolean("ok") && payload.optInt("selected_quality", Int.MIN_VALUE) == tier) {
                                resolvedCallback(raw)
                            } else {
                                error = "This quality is unavailable. Current playback is unchanged."
                            }
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { error = "Couldn't switch quality. Current playback is unchanged." }
                        finally { selecting = false }
                    }
                }) {
                    val label = when (tier) {
                        MobsterCommunityMedia.AUTO_QUALITY -> "Auto"
                        0 -> "Original"
                        else -> "${tier}p"
                    }
                    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp),
                        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        MobsterChoiceMark(tier == selectedQuality)
                        Column(Modifier.padding(start = 12.dp)) {
                            Text(label, style = MaterialTheme.typography.titleMedium)
                            if (tier == MobsterCommunityMedia.AUTO_QUALITY)
                                Text("Recommended", style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }
            Spacer(Modifier.height(16.dp))
        }
    }
}
