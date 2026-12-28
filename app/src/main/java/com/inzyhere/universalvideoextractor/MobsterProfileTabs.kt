package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.lazy.grid.LazyGridState
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.paging.compose.LazyPagingItems
import androidx.paging.compose.collectAsLazyPagingItems

/** Both profile hosts use this same content taxonomy and routing policy. */
internal enum class MobsterProfileTab(val key: String, val label: String) {
    Posts("posts", "Posts"), Reels("reels", "Reels"),
    Images("images", "Images"), Songs("songs", "Songs");

    val cacheKey: String get() = "media-" + key
    fun accepts(post: NativePost): Boolean = when (this) {
        Posts -> !post.asset || (post.kind=="video" && !post.isKnownShort)
        Reels -> post.isKnownShort
        Images -> post.pages.any { it.kind=="image" }
        Songs -> post.kind=="audio"
    }
}

internal class MobsterProfileContent(
    val tab: MobsterProfileTab,
    val grid: LazyGridState,
    val rows: LazyPagingItems<NativePost>?,
    val select: (MobsterProfileTab) -> Unit
)

@Composable
internal fun rememberMobsterProfileContent(
    viewer: String, target: String, generation: Long,
    revision: Long, localRevision: Long=0L, refreshKey: Int=0,
    active: Boolean=true
): MobsterProfileContent {
    val context = LocalContext.current
    val current = rememberUpdatedState(active)
    val latestRevision = rememberUpdatedState(revision)
    var chosen by rememberSaveable(viewer,target,generation) { mutableStateOf(MobsterProfileTab.Posts.key) }
    var visited by rememberSaveable(viewer,target,generation) { mutableStateOf(arrayListOf(MobsterProfileTab.Posts.key)) }
    val tab = MobsterProfileTab.entries.firstOrNull { it.key == chosen } ?: MobsterProfileTab.Posts
    var selectedState: LazyGridState? = null
    var selectedRows: LazyPagingItems<NativePost>? = null
    // Keep visited pager collectors and grid states alive when a different tab
    // or a child route is shown. Unvisited tabs never fetch ahead of a tap.
    MobsterProfileTab.entries.forEach { lane ->
        key(viewer,target,generation,lane.key) {
            val grid = rememberLazyGridState()
            if (lane == tab) selectedState = grid
            if (active && (lane.key in visited || lane == tab)) {
                val repository=remember(viewer,target,generation,lane) {
                    MobsterPublicProfileRepository(context,viewer,target,lane.cacheKey,generation,
                        revision={latestRevision.value}, active={
                            current.value && MobsterSession.accountId.value==viewer &&
                                MobsterSession.sessionGeneration.value==generation
                        })
                }
                val rows = repository.posts.collectAsLazyPagingItems()
                var appliedRemote by remember(repository) { mutableLongStateOf(revision) }
                var appliedLocal by remember(repository) { mutableLongStateOf(localRevision) }
                var appliedExplicit by remember(repository) { mutableIntStateOf(refreshKey) }
                LaunchedEffect(repository,revision,localRevision,refreshKey) {
                    if (current.value && (appliedRemote!=revision || appliedLocal!=localRevision ||
                            appliedExplicit!=refreshKey)) {
                        appliedRemote=revision; appliedLocal=localRevision; appliedExplicit=refreshKey
                        rows.refresh()
                    }
                }
                if (lane == tab) selectedRows = rows
            }
        }
    }
    return MobsterProfileContent(tab, requireNotNull(selectedState), selectedRows) { next ->
        if (next.key !in visited) visited = ArrayList(visited + next.key)
        chosen = next.key
    }
}

@Composable
internal fun MobsterProfileTabs(content: MobsterProfileContent) {
    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.SpaceBetween) {
        MobsterProfileTab.entries.forEach { tab ->
            MobsterUnderlineTab(tab.label, content.tab == tab) { content.select(tab) }
        }
    }
}
