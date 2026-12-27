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

internal data class DiscussionCommentCounts(val published: Long, val pending: Long? = null) {
    val compactLabel: String get() = if ((pending ?: 0) > 0) "$published · $pending pending" else "$published"
    companion object {
        fun from(result: JSONObject): DiscussionCommentCounts? {
            val count = result.optLong("commentCount", -1).takeIf { it >= 0 } ?: return null
            return DiscussionCommentCounts(count, result.optLong("pendingCommentCount", -1).takeIf { it >= 0 })
        }
    }
}
internal data class VideoEngagementCounts(val comments: DiscussionCommentCounts, val likes: Long?,
    val discussionId: String?, val externalKey: String?) {
    companion object {
        fun from(result: JSONObject): VideoEngagementCounts? {
            val comments = DiscussionCommentCounts.from(result) ?: return null
            return VideoEngagementCounts(comments, result.optLong("likeCount", -1).takeIf {
                result.has("likeCount") && !result.isNull("likeCount") && it >= 0
            }, result.optString("discussionId").takeUnless { result.isNull("discussionId") || it.isBlank() },
                result.optString("externalKey").takeUnless { result.isNull("externalKey") || it.isBlank() })
        }
    }
}

/** Read Mobster counts for an active player only. Library changes are emitted
 * after the authoritative server reaction commits, not on an optimistic tap. */
@Composable
internal fun rememberVideoEngagementCounts(url: String, enabled: Boolean, opened: Boolean): VideoEngagementCounts? {
    if (!enabled) return null
    // Never send local paths or credential-bearing URLs during automatic reads.
    val eligible = remember(url) {
        runCatching {
            val uri = java.net.URI(url)
            uri.scheme.equals("https", ignoreCase = true) && !uri.host.isNullOrBlank() && uri.userInfo == null
        }.getOrDefault(false)
    }
    if (!eligible) return null
    val owner by MobsterSession.accountId.collectAsState()
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val resumed = lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    val revision by MobsterNativeLibrary.reactionChanges.collectAsState()
    var counts by remember(owner, url) { mutableStateOf<VideoEngagementCounts?>(null) }
    val realtime by MobsterRealtime.view.collectAsState()
    val commentRevision = realtime.revisions["comments"]?.takeIf { realtime.owner == owner } ?: 0L
    val subscription = counts?.discussionId?.let { MobsterRealtimeScope("engagement", it) }
        ?: counts?.externalKey?.let { MobsterRealtimeScope("external_engagement", it) }
    MobsterRealtimeLease(owner, subscription, enabled && !opened && subscription != null)
    val snapshot = subscription?.let { realtime.snapshots[it] }.takeIf { realtime.owner == owner && realtime.online }
    LaunchedEffect(owner, url, enabled, opened, resumed, revision, commentRevision, snapshot) {
        val account = owner ?: return@LaunchedEffect
        if (!enabled) { counts = null; return@LaunchedEffect }
        if (opened || !resumed) return@LaunchedEffect
        val native = url.takeIf { MobsterCommunityMedia.isReference(it) }?.substringAfterLast('/')
        try {
            val body = if (native != null) JSONObject().put("postId", native) else JSONObject().put("url", url)
            val result = MobsterSession.authenticated("POST", "/community/discussions/count", body, expectedId = account)
            val fresh = VideoEngagementCounts.from(result)
            if (MobsterSession.accountId.value == account) counts = fresh
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { counts = null }
    }
    return counts
}

/** Resolve only on explicit opening; all surfaces use the same backend thread. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterDiscussionAction(url: String, modifier: Modifier = Modifier,
                                     tint: Color = MaterialTheme.colorScheme.onSurfaceVariant,
                                     textAction: Boolean = false, labeledAction: Boolean = false,
                                     activeCount: Boolean = false, knownCount: DiscussionCommentCounts? = null,
                                     onOpenChanged: (Boolean) -> Unit = {}) {
    val owner by MobsterSession.accountId.collectAsState()
    var discussionOpen by remember(owner, url) { mutableStateOf(false) }
    val active = rememberVideoEngagementCounts(url, activeCount, discussionOpen)?.comments
    var sheetCount by remember(owner, url) { mutableStateOf<DiscussionCommentCounts?>(null) }
    val confirmed = knownCount ?: active
    LaunchedEffect(confirmed) { if (confirmed != null) sheetCount = confirmed }
    fun open() { discussionOpen = true; onOpenChanged(true) }
    fun close() { discussionOpen = false; onOpenChanged(false) }
    val count = sheetCount
    val label = count?.let { "Comments · ${it.compactLabel}" } ?: "Comments"
    if (labeledAction) MobsterWatchAction(Icons.Outlined.ChatBubbleOutline, label, onClick = ::open)
    else if (textAction) TextButton(onClick = ::open, modifier = modifier) { Text(label) }
    else Column(modifier, horizontalAlignment = Alignment.CenterHorizontally) {
        IconButton(onClick = ::open) {
            Icon(Icons.Outlined.ChatBubbleOutline, label, tint = tint)
        }
        if (count != null) Text(count.compactLabel, color = tint, style = MaterialTheme.typography.labelSmall)
    }
    if (discussionOpen) MobsterDiscussionSheet(url, onCount = { sheetCount = it }, onDismiss = ::close)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterDiscussionSheet(url: String, onCount: (DiscussionCommentCounts) -> Unit = {}, onDismiss: () -> Unit) {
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
