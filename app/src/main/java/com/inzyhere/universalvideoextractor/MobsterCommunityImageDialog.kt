package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import coil.request.CachePolicy
import coil.request.ImageRequest
import kotlinx.coroutines.CancellationException

@Composable
internal fun MobsterCommunityImageDialog(owner: String, post: String, onDismiss: () -> Unit, asset: Boolean = false) {
    val context = LocalContext.current
    val activeOwner by MobsterSession.accountId.collectAsState()
    var url by remember(owner, post) { mutableStateOf<String?>(null) }
    var busy by remember(owner, post) { mutableStateOf(true) }
    var failed by remember(owner, post) { mutableStateOf(false) }
    var revision by remember(owner, post) { mutableIntStateOf(0) }
    LaunchedEffect(activeOwner) { if (activeOwner != owner) onDismiss() }
    LaunchedEffect(owner, post, revision) {
        busy = true
        failed = false
        url = null
        try {
            val grant = MobsterCommunityMedia.grant(owner, post, asset)
            check(grant.getString("mediaType") == "image")
            if (MobsterSession.accountId.value == owner) url = grant.getString("url")
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { failed = true }
        finally { busy = false }
    }
    AlertDialog(onDismissRequest = onDismiss, title = { Text("Image") },
        text = {
            Column {
                if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (activeOwner == owner && !failed) url?.let { source ->
                    AsyncImage(model = ImageRequest.Builder(context).data(source)
                        .diskCachePolicy(CachePolicy.DISABLED).memoryCachePolicy(CachePolicy.DISABLED)
                        .networkCachePolicy(CachePolicy.DISABLED).build(),
                        contentDescription = "Community image", modifier = Modifier.fillMaxWidth().heightIn(max = 420.dp),
                        contentScale = ContentScale.Fit, onError = { failed = true })
                }
                if (failed) {
                    Text("Image unavailable.")
                    TextButton(onClick = { revision++ }) { Text("Retry") }
                }
            }
        }, confirmButton = { TextButton(onClick = onDismiss) { Text("Close") } })
}
