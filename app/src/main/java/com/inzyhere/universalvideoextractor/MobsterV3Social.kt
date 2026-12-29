package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.MusicNote
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Article
import androidx.compose.material.icons.outlined.Collections
import androidx.compose.foundation.background
import androidx.compose.ui.graphics.Color
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import coil.request.CachePolicy
import coil.request.ImageRequest
import kotlinx.coroutines.CancellationException

/** V3 contextual chrome: one title, opaque controls, no decorative header card. */
@Composable
internal fun MobsterV3SocialHeader(
    title: String,
    onBack: (() -> Unit)? = null,
    close: Boolean = false,
    trailing: (@Composable RowScope.() -> Unit)? = null
) {
    MobsterNativeTopBar(title, onBack, close = close, actions = { trailing?.invoke(this) })
}

@Composable
internal fun MobsterV3AccountRow(owner: String, name: String, subtitle: String, avatarAsset: String? = null,
                                onClick: (() -> Unit)? = null, trailing: (@Composable () -> Unit)? = null) {
    Row(Modifier.fillMaxWidth().heightIn(min = 56.dp)
        .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
        .padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        MobsterProfileAvatar(owner, avatarAsset, size = 40.dp)
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(name, style = MaterialTheme.typography.bodyLarge, fontWeight = FontWeight.Medium,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (subtitle.isNotBlank()) Text(subtitle, style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
        trailing?.invoke()
    }
}

/** Only account-authorized existing media; no persistent cache or decorative sample media. */
@Composable
internal fun MobsterV3NativeMedia(owner: String, post: NativePost, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val activeOwner by MobsterSession.accountId.collectAsState()
    val generation by MobsterSession.sessionGeneration.collectAsState()
    var imageUrl by remember(owner, generation, post.id, post.kind, post.public) { mutableStateOf<String?>(null) }
    var authorizedImageKey by remember(owner, generation, post.id, post.kind, post.public) { mutableStateOf<String?>(null) }
    if (post.kind in setOf("image","audio") && post.public && owner == activeOwner) LaunchedEffect(owner, generation, post.id, post.kind, post.public) {
        try {
            val grant = MobsterCommunityMedia.previewGrant(owner, post.id, post.asset, includeThumbnail = post.kind=="audio")
            if (grant.optString("mediaType") == post.kind && MobsterSession.accountId.value == owner &&
                MobsterSession.sessionGeneration.value == generation) {
                val url = if (post.kind == "audio") grant.optString("thumbnailUrl").takeIf { it.startsWith("https://") }
                    else grant.getString("url")
                val asset = grant.optString(if (post.asset) "assetId" else "attachmentContentId")
                authorizedImageKey = if (post.kind == "image" && (post.pages.firstOrNull()?.key == asset || (!post.carousel && post.row.optString("attachmentContentId") == asset)) && url != null)
                    mobsterImmutableImageKey(owner, generation, asset, url, "grid") else null
                imageUrl = url
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { authorizedImageKey = null; imageUrl = null }
    }
    Surface(modifier, color = MaterialTheme.colorScheme.surfaceVariant,
        shape = RoundedCornerShape(6.dp)) {
        Box(contentAlignment = Alignment.Center) {
            when {
                owner != activeOwner -> Unit
                post.public && post.kind in setOf("image","audio") && imageUrl != null -> AsyncImage(
                    model = ImageRequest.Builder(context).data(imageUrl).size(360)
                        .diskCachePolicy(CachePolicy.DISABLED).apply {
                            val imageKey = authorizedImageKey
                            if (imageKey != null) memoryCacheKey(imageKey).memoryCachePolicy(CachePolicy.ENABLED)
                            else memoryCachePolicy(CachePolicy.DISABLED)
                        }.build(),
                    contentDescription = post.title, modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                post.kind == "video" && post.public -> {
                    val frame = nativePoster(post.reference)
                    if (frame != null) Image(frame.asImageBitmap(), post.title,
                        Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                    else Icon(Icons.Outlined.PlayArrow, null, Modifier.size(26.dp))
                }
                post.kind == "audio" -> Icon(Icons.Outlined.MusicNote, null, Modifier.size(26.dp))
                post.kind == "text" -> Text(post.caption, Modifier.padding(8.dp),
                    style = MaterialTheme.typography.bodySmall, maxLines = 4, overflow = TextOverflow.Ellipsis)
                else -> Icon(Icons.Outlined.Article, null, Modifier.size(24.dp))
            }
            if (post.carousel) Icon(Icons.Outlined.Collections, "Carousel, ${post.pages.size} items",
                modifier = Modifier.align(Alignment.TopEnd).padding(5.dp)
                    .background(Color.Black.copy(alpha = .65f), RoundedCornerShape(5.dp)).padding(4.dp).size(18.dp),
                tint = Color.White)
        }
    }
}

@Composable
internal fun MobsterV3NativePostRow(owner: String, post: NativePost, onOpen: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onOpen).padding(vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        MobsterV3NativeMedia(owner, post, Modifier.size(width = 106.dp, height = 60.dp))
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text(post.title, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium,
                maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(listOf(post.creator, post.duration.takeIf { it > 0 }?.let { "%d:%02d".format(it / 60, it % 60) })
                .filterNotNull().joinToString(" · "), color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}
