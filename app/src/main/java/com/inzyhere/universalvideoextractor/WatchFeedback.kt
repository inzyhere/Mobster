package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun WatchFeedback(url: String, title: String, creator: String, platform: String,
                           surface: String, onHidden: () -> Unit) {
    val context = LocalContext.current
    val account by MobsterSession.accountId.collectAsState()
    val post = url.takeIf { MobsterCommunityMedia.isReference(it) && "/community/media/" in it }
        ?.substringAfterLast('/')
    var comments by remember(account, url) { mutableStateOf(false) }
    var report by remember(account, url) { mutableStateOf(false) }
    var satisfaction by remember(account, url) { mutableStateOf("") }
    val owner = account
    if (owner != null && post != null) {
        if (comments) ModalBottomSheet(onDismissRequest = { comments = false }) {
            MobsterNativeCommentScreen(owner, post) { comments = false }
        }
        if (report) MobsterReportDialog(owner, post, null) { report = false }
    }
    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState())) {
        if (owner != null && post != null) {
            TextButton(onClick = { comments = true }) { Text("Comments") }
            TextButton(onClick = { report = true }) { Text("Report") }
        }
        TextButton(onClick = {
            FeedEngagement.record(context, "not_interested", url, title, creator, platform, surface = surface)
            onHidden()
        }) { Text("Not interested") }
        if (creator.isNotBlank()) TextButton(onClick = {
            FeedEngagement.hideCreator(context, platform, creator)
            onHidden()
        }) { Text("Don’t recommend this creator") }
        for (positive in listOf(true, false)) {
            val label = if (positive) "Worth my time" else "Not worth my time"
            val selected = satisfaction == (if (positive) "positive" else "negative")
            TextButton(onClick = {
                satisfaction = FeedEngagement.setSatisfaction(context, url, title, creator, platform,
                    surface, positive = positive)
            }) { Text(if (selected) "Undo · $label" else label) }
        }
    }
}
