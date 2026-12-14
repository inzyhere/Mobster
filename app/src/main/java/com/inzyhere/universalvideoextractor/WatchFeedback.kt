package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.MoreHoriz
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun WatchFeedback(url: String, title: String, creator: String, platform: String,
                           surface: String, creatorId: String = "", onHidden: () -> Unit) {
    val context = LocalContext.current
    val account by MobsterSession.accountId.collectAsState()
    val post = url.takeIf { MobsterCommunityMedia.isReference(it) && "/community/media/" in it }
        ?.substringAfterLast('/')
    var comments by remember(account, url) { mutableStateOf(false) }
    var report by remember(account, url) { mutableStateOf(false) }
    var more by remember(account, url) { mutableStateOf(false) }
    var satisfaction by remember(account, url, surface) {
        mutableStateOf(FeedEngagement.satisfaction(context, url, surface))
    }
    val owner = account
    if (owner != null && post != null) {
        if (comments) ModalBottomSheet(onDismissRequest = { comments = false }) {
            MobsterNativeCommentScreen(owner, post) { comments = false }
        }
        if (report) MobsterReportDialog(owner, post, null) { report = false }
    }
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        if (owner != null && post != null) {
            TextButton(onClick = { comments = true }) { Text("Comments") }
        }
        Spacer(Modifier.weight(1f))
        IconButton(onClick = { more = true }) {
            Icon(Icons.Outlined.MoreHoriz, contentDescription = "More video feedback")
        }
    }
    if (more) ModalBottomSheet(onDismissRequest = { more = false }) {
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
            .navigationBarsPadding().padding(bottom = 12.dp)) {
            DropdownMenuItem(text = { Text("Not interested") }, onClick = {
                more = false
                FeedEngagement.record(context, "not_interested", url, title, creator, platform, surface = surface)
                onHidden()
            })
            if ((creator.isNotBlank() || creatorId.isNotBlank()) && platform.isNotBlank()) DropdownMenuItem(
                text = { Text("Don’t recommend this creator") }, onClick = {
                    more = false
                    FeedEngagement.hideCreator(context, platform, creator, creatorId)
                    onHidden()
                })
            for (positive in listOf(true, false)) {
                val label = if (positive) "Worth my time" else "Not worth my time"
                val selected = satisfaction == (if (positive) "positive" else "negative")
                DropdownMenuItem(text = { Text(if (selected) "Undo · $label" else label) }, onClick = {
                    satisfaction = FeedEngagement.setSatisfaction(context, url, title, creator, platform,
                        surface, positive = positive)
                    more = false
                })
            }
            if (owner != null && post != null) DropdownMenuItem(text = { Text("Report") }, onClick = {
                more = false
                report = true
            })
        }
    }
}
