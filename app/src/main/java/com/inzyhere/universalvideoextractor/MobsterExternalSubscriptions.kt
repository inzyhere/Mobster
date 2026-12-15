package com.inzyhere.universalvideoextractor

import android.net.Uri
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject
import java.net.URI
import java.util.Locale

internal object MobsterExternalSubscriptions {
    data class Entry(val key:String,val name:String)
    data class State(val owner:String?=null,val entries:List<Entry> = emptyList())
    private val providers=setOf("youtube","instagram","facebook","tiktok","x","vimeo","dailymotion","reddit","rumble","twitch","kick","odysee","bilibili","vk","bitchute","internet archive","wikimedia commons","soundcloud","bandcamp","peertube")
    private val scope=CoroutineScope(SupervisorJob()+Dispatchers.IO)
    private val mutex=Mutex()
    private val mutable=MutableStateFlow(State())
    val state=mutable.asStateFlow()
    private const val PATH="/me/subscriptions/external"

    fun key(platform:String,channelId:String,channelUrl:String):String? {
        val provider=when(val value=platform.trim().lowercase(Locale.ROOT)) {
            "twitter" -> "x"
            "youtube music" -> "youtube"
            else -> value
        }
        if(provider !in providers) return null
        if(provider=="peertube") {
            val u=runCatching { URI(channelUrl) }.getOrNull() ?: return null
            val host=u.host?.lowercase(Locale.ROOT) ?: return null
            if(u.scheme!="https" || '.' !in host || u.userInfo!=null || u.port !in setOf(-1,443) ||
                u.rawQuery!=null || u.rawFragment!=null ||
                !u.path.orEmpty().matches(Regex("/(?:accounts|video-channels)/[A-Za-z0-9_.@-]{1,100}/?"))) return null
            return provider+":https://"+host+u.path.trimEnd('/')
        }
        val id=channelId.trim()
        if(!id.matches(Regex("[A-Za-z0-9_@.~-]{1,180}"))) return null
        if(provider=="youtube" && !id.matches(Regex("UC[A-Za-z0-9_-]{22}"))) return null
        return provider+":"+id
    }

    fun cached(owner:String?):List<Entry> = mutable.value.takeIf { owner!=null && it.owner==owner }?.entries.orEmpty()

    fun start() {
        scope.launch {
            MobsterSession.accountId.collectLatest { owner ->
                mutable.value=State(owner)
                if(owner!=null) refresh(owner)
            }
        }
        scope.launch {
            MobsterRealtime.view.map { it.owner to (it.revisions["relationships"] ?: 0L) }
                .distinctUntilChanged().collectLatest { (owner,revision) ->
                    if(owner!=null && revision>0L) refresh(owner)
                }
        }
    }

    fun refreshAsync() {
        val owner=MobsterSession.accountId.value ?: return
        scope.launch { refresh(owner) }
    }

    suspend fun refresh(owner:String) = mutex.withLock {
        if(MobsterSession.accountId.value!=owner) return@withLock
        try {
            val result=linkedMapOf<String,Entry>()
            var cursor:String?=null
            val visited=mutableSetOf<String>()
            do {
                val path=PATH+(cursor?.let { "?after="+Uri.encode(it) } ?: "")
                val response=MobsterSession.authenticated("GET",path,expectedId=owner)
                if(MobsterSession.accountId.value!=owner) return@withLock
                val rows=response.getJSONArray("items")
                for(i in 0 until rows.length()) {
                    val row=rows.getJSONObject(i)
                    val item=Entry(row.getString("key"),row.getString("name"))
                    result[item.key]=item
                }
                val next=response.optString("nextCursor").takeIf { !response.isNull("nextCursor") && it.isNotBlank() }
                require(next==null || visited.add(next))
                cursor=next
            } while(cursor!=null)
            if(MobsterSession.accountId.value==owner) mutable.value=State(owner,result.values.toList())
        } catch(cancelled:CancellationException) { throw cancelled }
        catch(_:Exception) { /* Keep last confirmed account-scoped state. */ }
    }

    suspend fun change(owner:String,key:String,name:String,following:Boolean) = mutex.withLock {
        check(MobsterSession.accountId.value==owner)
        val safeName=name.filter { it.code>=32 && it.code!=127 }.take(100)
        val result=MobsterSession.authenticated("POST",PATH,JSONObject()
            .put("key",key).put("name",safeName).put("following",following),expectedId=owner)
        check(MobsterSession.accountId.value==owner && result.getString("key")==key && result.getBoolean("following")==following)
        val entries=cached(owner).filterNot { it.key==key }
        mutable.value=State(owner,(entries+if(following) listOf(Entry(key,result.getString("name"))) else emptyList()).sortedBy { it.key })
    }
}
