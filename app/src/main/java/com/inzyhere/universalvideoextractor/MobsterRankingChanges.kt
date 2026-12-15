package com.inzyhere.universalvideoextractor

import androidx.compose.runtime.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.collect

/** Invalidation only: no parallel event store, network polling or model. */
internal object MobsterRankingChanges {
    val revision=MutableStateFlow(0L)
    @Synchronized fun invalidate() { revision.value++ }
    fun feedback(event:org.json.JSONObject) {
        val kind=event.optString("type")
        if(kind in setOf("like","unlike","dislike","undislike","save","unsave",
                "not_interested","undo_not_interested","swipe_away","satisfied",
                "not_satisfied","undo_satisfaction","share_intent","search") ||
            qualifiedWatchEvidence(event) ||
            (kind in setOf("image_view_duration","text_view_duration") && event.optLong("value")>=10L))
            invalidate()
    }
}

/** Coalesce bursts, but don't starve continuous feedback with an unbounded debounce. */
@Composable
internal fun rememberAdaptiveRankingRevision(enabled:Boolean, owner:String?):Long {
    var revision by remember(enabled,owner) { mutableLongStateOf(MobsterRankingChanges.revision.value) }
    LaunchedEffect(enabled,owner) {
        if(!enabled) return@LaunchedEffect
        MobsterRankingChanges.revision.collect { incoming ->
            if(incoming!=revision) {
                delay(2500)
                revision=MobsterRankingChanges.revision.value
            }
        }
    }
    return revision
}
