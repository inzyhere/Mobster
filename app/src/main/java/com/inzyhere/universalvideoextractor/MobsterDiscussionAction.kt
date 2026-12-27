package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ChatBubbleOutline
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import org.json.JSONObject

/** Read counts for the active player only, never create a discussion from a feed impression. */
@Composable
internal fun rememberDiscussionCount(url: String, enabled: Boolean, opened: Boolean): Long? {
    val owner by MobsterSession.accountId.collectAsState()
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val resumed = lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    var count by remember(owner, url) { mutableStateOf<Long?>(null) }
    LaunchedEffect(owner, url, enabled, opened, resumed) {
        val account = owner ?: return@LaunchedEffect
        if (!enabled || opened || !resumed) return@LaunchedEffect
        val native = url.takeIf { MobsterCommunityMedia.isReference(it) }?.substringAfterLast('/')
        try {
            val body = if (native != null) JSONObject().put("postId", native) else JSONObject().put("url", url)
            val result = MobsterSession.authenticated("POST", "/community/discussions/count", body, expectedId = account)
            if (MobsterSession.accountId.value == account) count = result.getLong("commentCount").coerceAtLeast(0)
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { count = null }
    }
    return count
}

/** Resolve only on explicit opening; all surfaces use the same backend thread. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterDiscussionAction(url: String, modifier: Modifier = Modifier,
                                     tint: Color = MaterialTheme.colorScheme.onSurfaceVariant,
                                     textAction: Boolean = false, labeledAction: Boolean = false,
                                     activeCount: Boolean = false) {
    val owner by MobsterSession.accountId.collectAsState()
    var discussionOpen by remember(owner, url) { mutableStateOf(false) }
    val active = rememberDiscussionCount(url, activeCount, discussionOpen)
    var sheetCount by remember(owner, url) { mutableStateOf<Long?>(null) }
    LaunchedEffect(active) { if (active != null) sheetCount = active }
    val count = sheetCount
    val label = count?.let { "Comments · $it" } ?: "Comments"
    if (labeledAction) MobsterWatchAction(Icons.Outlined.ChatBubbleOutline, label, onClick = { discussionOpen = true })
    else if (textAction) TextButton(onClick = { discussionOpen = true }, modifier = modifier) { Text(label) }
    else Column(modifier, horizontalAlignment = Alignment.CenterHorizontally) {
        IconButton(onClick = { discussionOpen = true }) {
            Icon(Icons.Outlined.ChatBubbleOutline, label, tint = tint)
        }
        if (count != null) Text(count.toString(), color = tint, style = MaterialTheme.typography.labelSmall)
    }
    if (discussionOpen) MobsterDiscussionSheet(url, onCount = { sheetCount = it }) { discussionOpen = false }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterDiscussionSheet(url: String, onCount: (Long) -> Unit = {}, onDismiss: () -> Unit) {
    val owner by MobsterSession.accountId.collectAsState()
    ModalBottomSheet(onDismissRequest = onDismiss,
        containerColor = MaterialTheme.colorScheme.background,
        contentColor = MaterialTheme.colorScheme.onSurface) {
        val account = owner
        if (account == null) {
            Column(Modifier.fillMaxWidth().padding(24.dp)) {
                Text("Sign in to join the discussion.", style = MaterialTheme.typography.bodyMedium)
            }
        } else {
            val native = url.takeIf { MobsterCommunityMedia.isReference(it) }?.substringAfterLast('/')
            var target by remember(account, url) { mutableStateOf(native) }
            var error by remember(account, url) { mutableStateOf(false) }
            var retry by remember(account, url) { mutableIntStateOf(0) }
            LaunchedEffect(account, url, retry) {
                if (native != null) return@LaunchedEffect
                error = false
                try {
                    val result = MobsterSession.authenticated("POST", "/community/discussions/resolve",
                        JSONObject().put("url", url), expectedId = account)
                    check(result.getString("scope") == "mobster")
                    if (MobsterSession.accountId.value == account) target =
                        java.util.UUID.fromString(result.getString("postId")).toString()
                } catch (cancelled: CancellationException) { throw cancelled }
                catch (_: Exception) { error = true }
            }
            Column(Modifier.fillMaxWidth()) {
                if (native == null) Text("Mobster discussion", Modifier.padding(horizontal = 16.dp),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.labelMedium)
                val id = target
                if (id != null) MobsterNativeCommentScreen(account, id, onCount = onCount, onBack = onDismiss)
                else if (error) Column(Modifier.fillMaxWidth().padding(16.dp)) {
                    Text("Discussion unavailable for this video.")
                    TextButton(onClick = { retry++ }) { Text("Retry") }
                } else Box(Modifier.fillMaxWidth().padding(24.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator()
                }
            }
        }
    }
}
