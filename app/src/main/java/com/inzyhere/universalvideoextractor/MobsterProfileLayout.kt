package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyGridState
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import org.json.JSONObject

/** Same visual contract for the personal and visitor profiles; actions are
 * supplied by their respective authenticated route, never by the display model. */
@Composable
internal fun MobsterProfileIdentity(
    viewer: String,
    profile: JSONObject?,
    name: String,
    handle: String,
    avatarAsset: String?,
    onStat: (String) -> Unit,
    actions: @Composable RowScope.() -> Unit
) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        MobsterProfileAvatar(viewer, avatarAsset, size = 76.dp)
        listOf("Posts" to "publishedCount", "Followers" to "followerCount", "Following" to "followingCount")
            .forEach { (label, field) ->
                Column(Modifier.weight(1f).clickable { onStat(field) },
                    horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(profile?.takeIf { it.has(field) && !it.isNull(field) }?.optLong(field)?.toString() ?: "—",
                        style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                    Text(label, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
    }
    Text(name, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
    if (handle.isNotBlank()) Text("@$handle", style = MaterialTheme.typography.bodySmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant)
    profile?.optString("bio")?.takeIf { it.isNotBlank() }?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp), content = actions)
}

/** A single persistent three-column profile grid used by both routes. */
@Composable
internal fun MobsterProfileMediaGrid(
    viewer: String,
    state: LazyGridState,
    posts: List<NativePost>,
    modifier: Modifier = Modifier,
    tail: Dp = 0.dp,
    header: @Composable () -> Unit,
    footer: (@Composable () -> Unit)? = null,
    onOpen: (NativePost) -> Unit
) {
    val context = androidx.compose.ui.platform.LocalContext.current
    LazyVerticalGrid(columns = GridCells.Fixed(3), state = state, modifier = modifier,
        contentPadding = PaddingValues(bottom = tail + 12.dp),
        horizontalArrangement = Arrangement.spacedBy(2.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
        item(span = { GridItemSpan(maxLineSpan) }) {
            Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)) { header() }
        }
        items(posts, key = { it.id }) { post ->
            Box(Modifier.aspectRatio(1f).clickable {
                if (post.public && post.isKnownShort && MobsterSession.accountId.value == viewer) {
                    launchNativeProfileShorts(context, posts, post)
                } else if (post.public && post.kind == "video" && !post.carousel &&
                    MobsterSession.accountId.value == viewer) {
                    launchMobsterAudioOrActivity(context, nativePostVideoIntent(post))
                } else onOpen(post)
            }) {
                MobsterV3NativeMedia(viewer, post, Modifier.fillMaxSize())
            }
        }
        if (footer != null) item(span = { GridItemSpan(maxLineSpan) }) { footer() }
    }
}
