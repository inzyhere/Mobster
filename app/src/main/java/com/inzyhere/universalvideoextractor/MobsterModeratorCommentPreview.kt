package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import org.json.JSONObject

/** Explicit, account-scoped review of comment images; never auto-load the queue's media. */
@Composable
internal fun MobsterModeratorCommentPreview(owner: String, commentId: String, reportId: String?,
                                            onDismiss: () -> Unit) {
    val context = LocalContext.current
    val account by MobsterSession.accountId.collectAsState()
    val loader = remember(context) {
        coil.ImageLoader.Builder(context.applicationContext)
            .components { add(coil.decode.ImageDecoderDecoder.Factory()) }.build()
    }
    DisposableEffect(loader) { onDispose { loader.shutdown() } }
    var retry by remember(owner, commentId, reportId) { mutableIntStateOf(0) }
    var url by remember(owner, commentId, reportId, retry) { mutableStateOf<String?>(null) }
    var failed by remember(owner, commentId, reportId, retry) { mutableStateOf(false) }
    LaunchedEffect(account, owner, commentId, reportId, retry) {
        url = null
        failed = false
        if (account != owner) return@LaunchedEffect
        try {
            val id = java.util.UUID.fromString(commentId).toString()
            val body = JSONObject().put("reportId", reportId)
            val grant = MobsterSession.authenticated("POST", "/moderation/comment-media/$id",
                body, expectedId = owner)
            check(grant.getString("mediaType") == "image")
            val source = java.net.URI(grant.getString("url"))
            check(source.scheme == "https" && source.host != null &&
                source.userInfo == null && source.fragment == null)
            if (MobsterSession.accountId.value == owner) url = source.toString()
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { failed = true }
    }
    if (account != owner) return
    AlertDialog(onDismissRequest = onDismiss, title = { Text("Comment attachment") },
        text = {
            Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Review the image before making a decision.", style = MaterialTheme.typography.bodySmall)
                val source = url
                if (failed) {
                    Text("Attachment unavailable.", color = MaterialTheme.colorScheme.error)
                    TextButton(onClick = { retry++ }) { Text("Retry") }
                } else if (source == null) LinearProgressIndicator(Modifier.fillMaxWidth())
                else coil.compose.AsyncImage(
                    model = coil.request.ImageRequest.Builder(context).data(source)
                        .diskCachePolicy(coil.request.CachePolicy.DISABLED)
                        .memoryCachePolicy(coil.request.CachePolicy.DISABLED)
                        .size(960).build(),
                    imageLoader = loader, contentDescription = "Comment image or GIF",
                    modifier = Modifier.fillMaxWidth().heightIn(max = 320.dp),
                    contentScale = ContentScale.Fit, onError = { failed = true })
            }
        }, confirmButton = { TextButton(onClick = onDismiss) { Text("Close") } })
}
