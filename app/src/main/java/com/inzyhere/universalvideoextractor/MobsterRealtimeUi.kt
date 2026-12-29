package com.inzyhere.universalvideoextractor

import androidx.compose.runtime.*
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay

/** Consume invalidations only while the destination is active. Coalesce bursts. */
@Composable
internal fun MobsterRealtimeRevision(owner:String?, vararg topics:String):Long {
    MobsterRealtimeLease(owner)
    val view by MobsterRealtime.view.collectAsState()
    return if(owner!=null && view.owner==owner) topics.maxOfOrNull { view.revisions[it] ?: 0L } ?: 0L else 0L
}

/** Wait until an existing user operation completes; don't cancel it on a remote event.
 * Initial loading remains owned by the screen. */
@Composable
internal fun MobsterRealtimeRefresh(owner:String?, revision:Long, busy:Boolean,
                                   initialApplied:Long=0L,
                                   onRefresh: suspend () -> Unit) {
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val resumed=lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    var applied by remember(owner) { mutableLongStateOf(initialApplied) }
    val action by rememberUpdatedState(onRefresh)
    LaunchedEffect(owner,revision,busy,resumed) {
        if(owner==null || !resumed || busy || revision<=applied) return@LaunchedEffect
        delay(250)
        if(MobsterSession.accountId.value!=owner) return@LaunchedEffect
        try {
            action()
            applied=revision
        } catch(cancelled:CancellationException) { throw cancelled }
        catch(_:Exception) { applied=revision }
    }
}

@Composable
internal fun mobsterUnreadCount(owner:String?, enabled:Boolean):Int? {
    val revision=MobsterRealtimeRevision(owner,"notifications","relationships","content","comments")
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val resumed=lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    var count by remember(owner) { mutableStateOf<Int?>(null) }
    LaunchedEffect(owner,enabled,resumed,revision) {
        if(owner==null || !enabled || !resumed) { count=null; return@LaunchedEffect }
        if(revision>0) delay(250)
        try {
            val result=MobsterSession.authenticated("GET","/me/notifications?summary=1",expectedId=owner)
            if(MobsterSession.accountId.value==owner) count=result.getInt("unreadCount").coerceIn(0,100)
        } catch(cancelled:CancellationException) { throw cancelled }
        catch(_:Exception) { count=null }
    }
    return count
}

/** A bounded visible-only fallback for missed stream events or reconnects.
 * Keep current content visible and do not poll when the app is backgrounded. */
@Composable
internal fun MobsterVisibleSocialRefresh(owner:String?, visible:Boolean=true, busy:Boolean=false):Long {
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val resumed=lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    val latestBusy by rememberUpdatedState(busy)
    var tick by remember(owner) { mutableLongStateOf(0L) }
    var entered by remember(owner) { mutableStateOf(false) }
    LaunchedEffect(owner,visible,resumed) {
        if(owner==null || !visible || !resumed) return@LaunchedEffect
        if(entered && !latestBusy) tick++
        entered=true
        while(true) {
            delay(45_000)
            if(MobsterSession.accountId.value!=owner) break
            if(!latestBusy) tick++
        }
    }
    return tick
}
