package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.snapshotFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.distinctUntilChanged

/** Count only unconsumed entries. No request when layout has not measured a viewport. */
internal object MobsterFeedLookahead {
    const val HOME = 10
    const val MUSIC = 10
    const val LIVE = 6
    const val SHORTS = 3
    const val VIDEO_SEARCH = 8
    const val MAX_EMPTY_SEARCH_PAGES = 3

    fun nextEmptySearchPages(previous: Int, added: Int): Int =
        if (added > 0) 0 else (previous + 1).coerceAtMost(MAX_EMPTY_SEARCH_PAGES)

    fun needsPage(total: Int, lastVisible: Int, buffer: Int): Boolean =
        total > 0 && lastVisible >= 0 && total - lastVisible - 1 <= buffer

    /** Leading native section followed by a tail sentinel and unrelated provider rows. */
    fun needsSectionPage(total: Int, firstVisible: Int, lastVisible: Int, buffer: Int): Boolean =
        total >= 0 && firstVisible >= 0 && lastVisible >= firstVisible &&
            firstVisible <= total && total - lastVisible - 1 <= buffer
}

/**
 * A stable collector, not an effect keyed by loading or the current cursor.
 * The request owns its coroutine through completion. Null/loading emissions
 * do not re-enable the same cursor, preventing request storms on failures.
 * Change generation only for explicit refresh, source or account changes.
 */
@Composable
internal fun <T : Any> MobsterAutomaticTail(
    state: LazyListState,
    generation: Any?,
    buffer: Int,
    candidate: () -> T?,
    onLoad: suspend (T) -> Unit
) {
    val latestCandidate = rememberUpdatedState(candidate)
    val latestLoad = rememberUpdatedState(onLoad)
    LaunchedEffect(state, generation, buffer) {
        snapshotFlow {
            val layout = state.layoutInfo
            val last = layout.visibleItemsInfo.lastOrNull()?.index ?: -1
            if (MobsterFeedLookahead.needsPage(layout.totalItemsCount, last, buffer))
                latestCandidate.value() else null
        }.filterNotNull().distinctUntilChanged().collect { token ->
            latestLoad.value(token)
        }
    }
}
