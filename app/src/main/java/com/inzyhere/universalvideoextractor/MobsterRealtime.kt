package com.inzyhere.universalvideoextractor

import android.os.SystemClock
import androidx.compose.runtime.*
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.combine
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.HttpUrl.Companion.toHttpUrl
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import kotlin.random.Random

internal data class MobsterRealtimeScope(val kind: String, val id: String,
    val parentId: String? = null, val provider: String? = null, val providerStreamId: String? = null, val ids:List<String> = emptyList()) {
    fun json() = JSONObject().put("kind",kind).put("id",id).apply {
        parentId?.let { put("parentId",it) }
        provider?.let { put("provider",it) }
        providerStreamId?.let { put("providerStreamId",it) }
        if(ids.isNotEmpty()) put("ids",JSONArray(ids))
    }
    companion object {
        fun decode(value: JSONObject) = MobsterRealtimeScope(value.getString("kind"),value.getString("id"),
            value.optString("parentId").takeIf { it.isNotEmpty() },
            value.optString("provider").takeIf { it.isNotEmpty() },
            value.optString("providerStreamId").takeIf { it.isNotEmpty() },
            value.optJSONArray("ids")?.let { list -> List(list.length()) { list.getString(it) } } ?: emptyList())
    }
}

internal const val REALTIME_SCOPE_FALLBACK_GRACE_MS = 1_500L

internal fun realtimeSequence(raw:String):Long {
    require(raw.isNotEmpty() && raw.all { it in '0'..'9' })
    return raw.toLong().also { require(it>=0) }
}

internal object MobsterRealtime {
    val topics=setOf("notifications","library","relationships","profile","content","uploads","comments")
    data class View(val owner: String? = null, val online: Boolean = false,
        val revisions: Map<String,Long> = emptyMap(),
        val snapshots: Map<MobsterRealtimeScope,String> = emptyMap(),
        val fallbackSnapshots:Map<MobsterRealtimeScope,String> = emptyMap(),
        val sessionGeneration:Long = -1L) {
        fun matches(account:String?, stamp:Long):Boolean =
            account!=null && owner==account && sessionGeneration==stamp
        fun matchesCurrent(account:String?):Boolean =
            matches(account,MobsterSession.sessionGeneration.value) && MobsterSession.accountId.value==account
    }
    private val state=MutableStateFlow(View())
    val view=state.asStateFlow()
    private val main=CoroutineScope(SupervisorJob()+Dispatchers.Main.immediate)
    private val client=OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
        .connectTimeout(15,TimeUnit.SECONDS).pingInterval(25,TimeUnit.SECONDS).build()
    private data class Lease(val owner:String,val scope:MobsterRealtimeScope?)
    private val leases=linkedMapOf<Any,Lease>()
    private var activeOwner:String?=null
    private val replay=RealtimeAccountCursor()
    private var activeScopes=listOf<MobsterRealtimeScope>()
    private var cursor:String?
        get()=replay.cursor
        set(value) { replay.cursor=value }
    private var generation=0L
    private var job:Job?=null
    private var revision=0L

    init {
        main.launch {
            combine(MobsterSession.accountId,MobsterSession.sessionGeneration) { account,stamp -> account to stamp }
                .collect { reconcile() }
        }
        main.launch {
            // A single bounded repair request per foreground session, never
            // one HTTP request per visible card or one per scroll event.
            while(true) {
                delay(45_000L)
                val owner=activeOwner ?: continue
                val scope=activeScopes.singleOrNull()?.takeIf { it.kind=="reactions" } ?: continue
                if(state.value.online && state.value.snapshots.containsKey(scope)) continue
                val epoch=generation
                val stamp=MobsterSession.sessionGeneration.value
                try {
                    val result=MobsterSession.authenticated("POST","/community/discussions/count",
                        JSONObject().put("postIds",JSONArray(scope.ids)),expectedId=owner,
                        requestGuard={current(owner,epoch) && MobsterSession.sessionGeneration.value==stamp})
                    if(current(owner,epoch) && MobsterSession.sessionGeneration.value==stamp &&
                        !(state.value.online && state.value.snapshots.containsKey(scope))) {
                        val rows=result.getJSONArray("items")
                        require(rows.length()<=12)
                        state.value=state.value.copy(fallbackSnapshots=mapOf(scope to result.toString()))
                    }
                } catch(cancelled:CancellationException) {
                    if(!isActive) throw cancelled
                } catch(_:Exception) { /* retain last confirmed card state */ }
            }
        }
    }

    // Compose lease registration is main-thread-only. Multiple surfaces share
    // one connection; the most recently mounted active view wins.
    fun attach(key:Any,owner:String,scope:MobsterRealtimeScope?) {
        leases[key]=Lease(owner,scope)
        reconcile()
    }
    fun detach(key:Any) {
        leases.remove(key)
        reconcile()
    }
    /** A push is only a hint; never advance the durable WebSocket cursor. */
    fun pushHint(owner:String) {
        main.launch {
            if(!state.value.matchesCurrent(owner)) return@launch
            revision++
            state.value=state.value.copy(revisions=state.value.revisions+("notifications" to revision))
        }
    }
    private fun reconcile() {
        val account=MobsterSession.accountId.value
        val stamp=MobsterSession.sessionGeneration.value
        // The socket follows foreground leases; replay state follows the exact
        // authenticated session. Backgrounding preserves it, reauthentication does not.
        val sessionChanged=replay.switchSession(account,stamp)
        if (sessionChanged) state.value=View(owner=account,sessionGeneration=stamp)
        val owner=account?.takeIf { id -> leases.values.any { it.owner==id } }
        val requested=leases.values.filter { it.owner==owner }.mapNotNull { it.scope }
        val last=requested.lastOrNull { it.kind!="reactions" }
        val reactionIds=requested.filter { it.kind=="reactions" }.map { it.id }.distinct().takeLast(12).sorted()
        val desired=when {
            last==null && reactionIds.isNotEmpty() -> listOf(MobsterRealtimeScope("reactions","feed",ids=reactionIds))
            last==null -> emptyList()
            last.kind in setOf("chat","pulse") -> requested.filter {
                it.id==last.id && it.kind in setOf("chat","pulse")
            }.distinctBy { it.kind }.takeLast(2).sortedBy { it.kind }
            else -> listOf(last)
        }
        if (!sessionChanged && owner==activeOwner && desired==activeScopes) return
        generation++
        job?.cancel()
        job=null
        state.value=state.value.copy(online=false,snapshots=emptyMap(),fallbackSnapshots=emptyMap())
        activeOwner=owner
        activeScopes=desired
        if (owner!=null) {
            val epoch=generation
            job=main.launch { delay(if(desired.any { it.kind=="reactions" }) 400L else 180L); connectLoop(owner,desired,epoch) }
        }
    }
    private fun current(owner:String,epoch:Long)=generation==epoch &&
        activeOwner==owner && MobsterSession.accountId.value==owner &&
        replay.matches(owner,MobsterSession.sessionGeneration.value)

    private sealed interface Signal {
        data object Open:Signal
        data class Text(val value:String):Signal
        data class End(val code:Int):Signal
    }
    private fun endpoint():String {
        val url=BuildConfig.MOBSTER_ACCOUNT_API_URL.toHttpUrl()
        require(url.isHttps && url.username.isEmpty() && url.password.isEmpty() &&
            url.encodedPath=="/" && url.query==null && url.fragment==null)
        return url.newBuilder().addPathSegments("v1/realtime").build().toString()
    }

    private suspend fun connectLoop(owner:String,subscriptions:List<MobsterRealtimeScope>,epoch:Long) {
        var backoff=1000L
        var rejected:String?=null
        while(current(owner,epoch)) {
            var socket:WebSocket?=null
            var token:String?=null
            val inbox=Channel<Signal>(capacity=8)
            var authenticated=false
            try {
                val access=MobsterSession.realtimeToken(owner,rejected)
                token=access
                rejected=null
                if(!current(owner,epoch)) return
                val request=Request.Builder().url(endpoint()).header("Authorization","Bearer $access").build()
                val initialDeadline=SystemClock.elapsedRealtime()+25_000L
                val ws=client.newWebSocket(request,object:WebSocketListener() {
                    private fun push(webSocket:WebSocket,event:Signal) {
                        if(!offerRealtimeSignal(inbox,event)) webSocket.cancel()
                    }
                    override fun onOpen(webSocket:WebSocket,response:Response) = push(webSocket,Signal.Open)
                    override fun onMessage(webSocket:WebSocket,text:String) {
                        if(text.length>270000) {
                            inbox.close()
                            webSocket.cancel()
                        } else push(webSocket,Signal.Text(text))
                    }
                    override fun onClosing(webSocket:WebSocket,code:Int,reason:String) {
                        push(webSocket,Signal.End(code))
                        webSocket.close(1000,null)
                    }
                    override fun onClosed(webSocket:WebSocket,code:Int,reason:String)=push(webSocket,Signal.End(code))
                    override fun onFailure(webSocket:WebSocket,t:Throwable,response:Response?) {
                        push(webSocket,Signal.End(response?.code ?: 1013))
                    }
                })
                socket=ws
                while(current(owner,epoch)) {
                    // An open TCP/WebSocket is not a valid protocol response.
                    // Bound the entire wait for the first accepted server frame.
                    val signal=if(authenticated) inbox.receive() else
                        withTimeout(realtimeOpeningRemainingMs(initialDeadline,SystemClock.elapsedRealtime())) { inbox.receive() }
                    // Receive suspends: a same-account session replacement can
                    // happen even before Open or a terminal callback arrives.
                    if(!current(owner,epoch)) return
                    when(signal) {
                        Signal.Open -> {
                            val resume=JSONObject().put("type","resume").put("cursor",cursor ?: JSONObject.NULL)
                            if(subscriptions.isNotEmpty()) resume.put("scopes",JSONArray(subscriptions.map { it.json() }))
                            check(ws.send(resume.toString()))
                            // The gateway authenticates before accepting and may
                            // legitimately remain silent for a current cursor
                            // with no scoped subscriptions.
                            if (!realtimeNeedsInitialFrame(cursor, subscriptions.isNotEmpty())) {
                                authenticated=true
                                backoff=1000L
                                state.value=state.value.copy(online=true)
                            }
                        }
                        is Signal.Text -> {
                            if(!current(owner,epoch)) return
                            val frame=JSONObject(signal.value)
                            when(frame.getString("type")) {
                                "events" -> {
                                    require(frame.getInt("version")==1)
                                    val next=frame.getString("cursor")
                                    val end=realtimeSequence(next)
                                    val changed=mutableSetOf<String>()
                                    val events=frame.getJSONArray("events")
                                    require(events.length()<=64)
                                    if(frame.getBoolean("reset")) {
                                        require(events.length()==0)
                                        val names=frame.getJSONArray("topics")
                                        for(i in 0 until names.length()) changed.add(names.getString(i))
                                        require(changed==topics)
                                    } else {
                                        var previous=realtimeSequence(requireNotNull(cursor))
                                        for(i in 0 until events.length()) {
                                            val item=events.getJSONObject(i)
                                            val seq=realtimeSequence(item.getString("sequence"))
                                            require(previous<Long.MAX_VALUE && seq==previous+1)
                                            previous=seq
                                            changed.add(item.getString("topic"))
                                        }
                                        require(previous==end && topics.containsAll(changed))
                                    }
                                    val revisions=state.value.revisions.toMutableMap()
                                    changed.forEach { revisions[it]=++revision }
                                    state.value=state.value.copy(online=true,revisions=revisions)
                                    // In-memory dirty generations are the ACK boundary.
                                    // A new process never resumes this cursor without a reset.
                                    cursor=next
                                    check(ws.send(JSONObject().put("type","ack").put("cursor",next).toString()))
                                }
                                "scope" -> {
                                    val sub=MobsterRealtimeScope.decode(frame.getJSONObject("scope"))
                                    require(sub in subscriptions)
                                    val stamp=frame.getString("revision")
                                    require(stamp.matches(Regex("[0-9a-f]{64}")))
                                    val snapshot=if(frame.getBoolean("available")) frame.getJSONObject("data").toString() else ""
                                    state.value=state.value.copy(online=true,
                                        snapshots=state.value.snapshots+(sub to snapshot))
                                    check(ws.send(JSONObject().put("type","ack_scope").put("scope",sub.json())
                                        .put("revision",stamp).toString()))
                                }
                                else -> error("Unknown realtime frame")
                            }
                            authenticated=true
                            backoff=1000L
                        }
                        is Signal.End -> {
                            // Explicit expired native credentials may be rotated.
                            // A proxy/disabled gateway 403 is not proof of expiry.
                            if(signal.code==4401) { rejected=token; backoff=maxOf(backoff,5000L) }
                            if(signal.code in setOf(403,404,503,4400)) backoff=maxOf(backoff,30000L)
                            break
                        }
                    }
                }
            } catch(cancelled:CancellationException) {
                if(cancelled !is TimeoutCancellationException) throw cancelled
            } catch(_:Exception) {
                // No credentials or server content in logs.
            } finally {
                socket?.cancel()
                inbox.cancel()
                if(current(owner,epoch)) state.value=state.value.copy(online=false,snapshots=emptyMap())
            }
            if(current(owner,epoch)) {
                delay(backoff+Random.nextLong(0,backoff/3+1))
                backoff=(backoff*2).coerceAtMost(60000L)
            }
        }
    }
}

@Composable
internal fun MobsterRealtimeLease(owner:String?, scope:MobsterRealtimeScope?=null, enabled:Boolean=true) {
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val resumed=lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    val key=remember { Any() }
    DisposableEffect(owner,scope,resumed,enabled) {
        if(owner!=null && resumed && enabled) MobsterRealtime.attach(key,owner,scope)
        onDispose { MobsterRealtime.detach(key) }
    }
}
