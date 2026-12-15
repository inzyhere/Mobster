package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import org.json.JSONObject

/** Select already uploaded and published media belonging to this account. */
@Composable
internal fun MobsterNativeAssetPicker(
    owner: String, onDismiss: () -> Unit, onSelect: (JSONObject) -> Unit,
    avatarOnly: Boolean = false, onOpenUploads: (() -> Unit)? = null,
    commentMimeTypes: Set<String>? = null
) {
    var assets by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var loading by remember(owner) { mutableStateOf(true) }
    var error by remember(owner) { mutableStateOf(false) }
    var retry by remember(owner) { mutableIntStateOf(0) }
    LaunchedEffect(owner, retry, commentMimeTypes) {
        loading = true
        error = false
        try {
            val result = MobsterSession.authenticated("GET", "/me/uploads?limit=100", expectedId = owner)
            val rows = result.getJSONArray("items")
            if (MobsterSession.accountId.value == owner) {
                assets = List(rows.length()) { rows.getJSONObject(it) }.filter {
                    !it.isNull("contentId") && it.optString("contentId").isNotBlank() &&
                        it.optString("uploadState") == "verified" &&
                        it.optString("publicationState") == "published" &&
                        it.optString("visibility") == "public" &&
                        it.optString("rightsState") == "cleared" &&
                        it.optString("moderationState") == "approved" &&
                        it.optString("safetyState") in setOf("clean","unscanned") &&
                        it.optString("availabilityState") == "available" &&
                        it.optString("mediaType") in setOf("image", "video", "audio") &&
                        (commentMimeTypes == null || (it.optString("mediaType") == "image" &&
                            it.optString("mimeType").lowercase() in commentMimeTypes &&
                            it.optLong("sizeBytes") in 1L..5242880L)) &&
                        (!avatarOnly || (it.optString("mediaType") == "image" &&
                            it.optString("mimeType").lowercase() in setOf("image/jpeg","image/png","image/webp") &&
                            it.optLong("sizeBytes") in 1L..524288L)) &&
                        (it.optString("mediaType") != "audio" ||
                            it.optString("mimeType").lowercase() in setOf("audio/mpeg", "audio/mp3"))
                }
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { error = true }
        finally { loading = false }
    }
    AlertDialog(onDismissRequest = onDismiss, title = { Text(if (avatarOnly) "Choose profile photo" else if (commentMimeTypes != null) "Choose attachment" else "Attach your media") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(if (avatarOnly) "Choose an approved profile image (up to 512 KiB)."
                    else if (commentMimeTypes != null) "Choose a published image or GIF from your uploads (up to 5 MiB)."
                    else "Choose from your latest 100 uploads. Only published images, videos and MP3 audio can be attached.")
                if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (error) {
                    Text("Could not load your uploads.", color = MaterialTheme.colorScheme.error)
                    TextButton(onClick = { retry++ }) { Text("Retry") }
                } else if (!loading && assets.isEmpty()) {
                    Text(if (avatarOnly) "No approved profile images yet." else "No eligible media yet.")
                }
                LazyColumn(Modifier.heightIn(max = 260.dp)) {
                    items(assets, key = { it.getString("uploadId") }) { asset ->
                        TextButton(onClick = {
                            if (MobsterSession.accountId.value == owner) onSelect(asset)
                        }, modifier = Modifier.fillMaxWidth()) {
                            val kind = asset.getString("mediaType")
                            if (kind == "image") Box(Modifier.size(44.dp)) {
                                MobsterProfileAvatar(owner, asset.getString("contentId"))
                            }
                            Column(Modifier.weight(1f).padding(start = 10.dp)) {
                                Text(kind.replaceFirstChar { it.titlecase() })
                                val size = android.text.format.Formatter.formatShortFileSize(
                                    androidx.compose.ui.platform.LocalContext.current, asset.optLong("sizeBytes"))
                                Text(listOf(relativePostTime(asset.optString("createdAt")), size)
                                    .filter { it.isNotBlank() }.joinToString(" · "), style = MaterialTheme.typography.bodySmall)
                            }
                        }
                    }
                }
            }
        }, confirmButton = {
            if (avatarOnly && onOpenUploads != null) TextButton(onClick = onOpenUploads) { Text("My uploads") }
            TextButton(onClick = onDismiss) { Text("Close") }
        })
}
