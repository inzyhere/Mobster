package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.Dp
import coil.compose.AsyncImage
import kotlinx.coroutines.CancellationException

/** Resolve the actual creator, never use a video thumbnail or username initial as an avatar. */
@Composable
internal fun MobsterPlaybackCreatorAvatar(
    mediaUrl: String,
    channelId: String,
    metadataAvatar: String,
    size: Dp,
    active: Boolean = true,
) {
    val owner by MobsterSession.accountId.collectAsState()
    val token by YouTubeAccountSession.accessToken.collectAsState()
    val native = MobsterCommunityMedia.isReference(mediaUrl)
    var asset by remember(owner, mediaUrl, native) { mutableStateOf<String?>(null) }
    var external by remember(owner, token, mediaUrl, channelId, metadataAvatar) {
        mutableStateOf(validatedPlaybackAvatar(metadataAvatar))
    }
    LaunchedEffect(owner, mediaUrl, native, active) {
        asset = null
        val current = owner ?: return@LaunchedEffect
        if (!native || !active) return@LaunchedEffect
        try {
            // Resolve the creator against the actual visible media, including history
            // launches that did not retain a creator ID.
            val mediaId = mediaUrl.substringAfterLast('/')
            val profile = MobsterSession.authenticated("GET", "/community/posts/$mediaId", expectedId = current)
            if (MobsterSession.accountId.value == current && profile.optString("contentId") == mediaId) {
                asset = profile.optString("avatarAssetId").takeIf { it.isNotBlank() && it != "null" }
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { /* Do not substitute a different creator. */ }
    }
    LaunchedEffect(owner, token, mediaUrl, channelId, metadataAvatar, native, active) {
        external = if (native) "" else validatedPlaybackAvatar(metadataAvatar)
        val current = token ?: return@LaunchedEffect
        if (!active || native || external.isNotEmpty() || MobsterYouTubeEmbedContract.videoId(mediaUrl) == null) return@LaunchedEffect
        try {
            val photo = YouTubeAccountClient.loadCreatorAvatar(current, channelId, mediaUrl)
            if (YouTubeAccountSession.accessToken.value == current && MobsterSession.accountId.value == owner)
                external = validatedPlaybackAvatar(photo)
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { /* Official lookup unavailable; show generic person. */ }
    }
    val current = owner
    if (native && current != null) {
        MobsterProfileAvatar(current, asset, size)
    } else {
        Surface(shape = CircleShape, modifier = Modifier.size(size), color = MaterialTheme.colorScheme.surfaceVariant) {
            Box(contentAlignment = Alignment.Center) {
                Icon(Icons.Outlined.Person, contentDescription = null, modifier = Modifier.size(size * .5f))
                if (!native && external.isNotEmpty()) {
                    AsyncImage(model = external, contentDescription = "Creator photo",
                        modifier = Modifier.fillMaxSize().clip(CircleShape), contentScale = ContentScale.Crop)
                }
            }
        }
    }
}
