package com.inzyhere.universalvideoextractor

import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Flag
import androidx.compose.runtime.*

/** The Watch page keeps reporting; feed ranking preferences stay on feed cards. */
@Composable
internal fun WatchFeedback(url: String) {
    val account by MobsterSession.accountId.collectAsState()
    val owner = account ?: return
    val post = url.takeIf { MobsterCommunityMedia.isReference(it) }
        ?.substringAfterLast('/') ?: return
    var report by remember(owner, post) { mutableStateOf(false) }
    MobsterWatchAction(Icons.Outlined.Flag, "Report", onClick = { report = true })
    if (report) MobsterReportDialog(owner, post, null) { report = false }
}
