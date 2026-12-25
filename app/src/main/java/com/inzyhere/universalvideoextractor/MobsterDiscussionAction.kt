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
import org.json.JSONObject

/** Resolve only on explicit opening; all surfaces use the same backend thread. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterDiscussionAction(url: String, modifier: Modifier = Modifier,
                                     tint: Color = MaterialTheme.colorScheme.onSurfaceVariant,
                                     textAction: Boolean = false, labeledAction: Boolean = false) {
    val owner by MobsterSession.accountId.collectAsState()
    var discussionOpen by remember(owner, url) { mutableStateOf(false) }
    if (labeledAction) MobsterWatchAction(Icons.Outlined.ChatBubbleOutline, "Comments", onClick = { discussionOpen = true })
    else if (textAction) TextButton(onClick = { discussionOpen = true }, modifier = modifier) { Text("Comments") }
    else IconButton(onClick = { discussionOpen = true }, modifier = modifier) {
        Icon(Icons.Outlined.ChatBubbleOutline, "Comments", tint = tint)
    }
    if (discussionOpen) MobsterDiscussionSheet(url) { discussionOpen = false }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterDiscussionSheet(url: String, onDismiss: () -> Unit) {
    val owner by MobsterSession.accountId.collectAsState()
    ModalBottomSheet(onDismissRequest = onDismiss,
        containerColor = MaterialTheme.colorScheme.surface.copy(alpha = .96f),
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
                if (id != null) MobsterNativeCommentScreen(account, id, onBack = onDismiss)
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
