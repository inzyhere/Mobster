package com.inzyhere.universalvideoextractor

import android.content.Intent
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.MusicNote
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import coil.request.CachePolicy
import coil.request.ImageRequest
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.UUID

internal object MobsterHomePublication {
    private val changes = MutableStateFlow(0L)
    val revision = changes.asStateFlow()
    fun published() { changes.value++ }
}

internal data class MobsterHomeAsset(val id: String, val kind: String, val title: String, val creator: String, val creatorId: String = "")

/** Ranked native catalogue. No signed URL is written to the discovery cache. */
internal suspend fun loadMobsterHomeAssets(owner: String): List<MobsterHomeAsset> {
    val result = MobsterSession.authenticated("GET", "/feed?surface=home&limit=20", expectedId = owner)
    check(MobsterSession.accountId.value == owner)
    val items = result.optJSONArray("items") ?: return emptyList()
    return (0 until items.length()).mapNotNull { index ->
        val row = items.optJSONObject(index) ?: return@mapNotNull null
        val kind = row.optString("mediaType")
        if (row.optString("sourceType") != "catalogue_asset" || kind !in setOf("image","video","audio")) return@mapNotNull null
        val id = runCatching { UUID.fromString(row.getString("contentId")).toString() }.getOrNull() ?: return@mapNotNull null
        MobsterHomeAsset(id, kind, row.optString("title").take(300), row.optString("creatorName").take(160), row.optString("creatorId"))
    }.distinctBy { it.id }.take(6)
}

@Composable
internal fun MobsterHomeAssetCard(owner: String, asset: MobsterHomeAsset) {
    val context = LocalContext.current
    val reference = remember(asset.id) { MobsterCommunityMedia.reference(asset.id, asset = true) }
    var image by remember(owner, asset.id) { mutableStateOf<String?>(null) }
    var report by remember(owner, asset.id) { mutableStateOf(false) }
    if (report) MobsterReportDialog(owner, asset.id, null, onDismiss = { report = false })
    LaunchedEffect(owner, asset.id, asset.kind) {
        if (asset.kind == "image") {
            try {
                val media = MobsterCommunityMedia.grant(owner, asset.id, asset = true)
                if (media.optString("mediaType") == "image" && MobsterSession.accountId.value == owner)
                    image = media.getString("url")
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { image = null }
        }
    }
    MobsterSectionCard(Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md)) {
        Column {
            if (asset.kind == "image" && image != null) AsyncImage(
                model = ImageRequest.Builder(context).data(image)
                    .diskCachePolicy(CachePolicy.DISABLED).memoryCachePolicy(CachePolicy.DISABLED).build(),
                contentDescription = asset.title, modifier = Modifier.fillMaxWidth().aspectRatio(16f / 9f),
                contentScale = ContentScale.Fit)
            MobsterListRow(
                icon = when (asset.kind) {
                    "image" -> Icons.Outlined.Image
                    "audio" -> Icons.Outlined.MusicNote
                    else -> Icons.Outlined.PlayArrow
                },
                title = asset.title.ifBlank { "Mobster media" },
                subtitle = asset.creator.ifBlank { "Mobster" },
                onClick = if (asset.kind == "image") null else ({
                    if (MobsterSession.accountId.value == owner) {
                        val intent = (if (asset.kind == "audio") Intent(context, MobsterAudioPlayerActivity::class.java) else Intent(VideoRequest.ACTION))
                            .putExtra(VideoRequest.EXTRA_PLAYER_URL, reference)
                            .putExtra(VideoRequest.EXTRA_PLAYER_TITLE, asset.title)
                            .putExtra(VideoRequest.EXTRA_PLAYER_UPLOADER, asset.creator)
                            .putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, "Mobster")
                            .putExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_ID, asset.creatorId)
                            .putExtra(VideoRequest.EXTRA_PLAYER_SURFACE, if (asset.kind == "audio") "music" else "home")
                        launchMobsterAudioOrActivity(context, intent)
                    }
                })
            )
            TextButton(onClick = { report = true }) { Text("Report") }
        }
    }
}
