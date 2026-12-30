package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.clickable
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.ui.Alignment
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import org.json.JSONObject
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private object LiveChatApi {
    data class Message(val id:String,val authorId:String,val name:String,val body:String,val pending:Boolean)
    private fun id(value:String):String = value.also { require(UUID.fromString(it).toString()==it) }
    private suspend fun request(owner:String,room:String,method:String,tail:String="",body:JSONObject?=null):JSONObject {
        check(MobsterSession.accountId.value==owner)
        val result=MobsterSession.authenticated(method,"/live/rooms/${id(room)}/chat$tail",body,expectedId=owner)
        currentCoroutineContext().ensureActive()
        check(MobsterSession.accountId.value==owner)
        return result
    }
    suspend fun read(owner:String,room:String):List<Message> {
        return decode(owner,room,request(owner,room,"GET"))
    }
    fun decode(owner:String,room:String,response:JSONObject):List<Message> {
        require(response.getString("roomId")==room)
        val items=response.getJSONArray("items")
        require(items.length()<=50)
        return (0 until items.length()).mapNotNull {
            val row=items.getJSONObject(it)
            val author=id(row.getString("authorId"))
            val state=row.getString("state")
            if(state!="approved" && !(state=="pending" && author==owner)) null
            else Message(id(row.getString("messageId")),author,row.optString("authorName").take(100),
                row.getString("body").take(300),state=="pending")
        }.distinctBy { it.id }
    }
    suspend fun send(owner:String,room:String,messageId:String,body:String) {
        val result=request(owner,room,"POST",body=JSONObject().put("messageId",id(messageId)).put("body",body))
        require(result.getString("messageId")==messageId && result.getString("state") in setOf("pending","approved"))
    }
    suspend fun report(owner:String,room:String,messageId:String,reason:String) {
        require(reason in setOf("spam","harassment","sexual_content","violence","other"))
        val result=request(owner,room,"POST","/report",JSONObject().put("messageId",id(messageId)).put("reason",reason))
        require(result.getBoolean("accepted"))
    }
    suspend fun remove(owner:String,room:String,messageId:String) {
        val result=request(owner,room,"POST","/remove",JSONObject().put("messageId",id(messageId)))
        require(result.getString("messageId")==messageId && result.getString("state")=="removed")
    }
}

@Composable
internal fun MobsterLiveChat(owner:String,room:String,modifier:Modifier=Modifier,immersive:Boolean=false) {
    val scope=rememberCoroutineScope()
    val subscription=remember(room) { MobsterRealtimeScope("chat",room) }
    MobsterRealtimeLease(owner,subscription)
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val resumed=lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    val realtime = MobsterRealtime.view.collectAsState().value
    val pushed=realtime.snapshots[subscription].takeIf { realtime.matchesCurrent(owner) && realtime.online }
    val latestPushed by rememberUpdatedState(pushed)
    var messages by remember { mutableStateOf<List<LiveChatApi.Message>>(emptyList()) }
    var text by remember { mutableStateOf("") }
    var draft by remember { mutableStateOf<Pair<String,String>?>(null) }
    var busy by remember { mutableStateOf(false) }
    var readError by remember { mutableStateOf("") }
    var writeError by remember { mutableStateOf("") }
    var polling by remember { mutableStateOf(true) }
    var refresh by remember { mutableIntStateOf(0) }
    var reportId by remember { mutableStateOf<String?>(null) }
    var reportReason by remember { mutableStateOf<String?>(null) }
    val list=rememberLazyListState()
    LaunchedEffect(owner,room,resumed,pushed) {
        if(!resumed || pushed==null || !realtime.matchesCurrent(owner)) return@LaunchedEffect
        try {
            if(pushed.isEmpty()) {
                messages=emptyList()
                readError="Chat unavailable."
            } else {
                val atTail=messages.isEmpty() || (list.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: -1)>=messages.lastIndex-1
                messages=LiveChatApi.decode(owner,room,JSONObject(pushed))
                readError=""
                polling=true
                if(atTail && messages.isNotEmpty()) list.scrollToItem(messages.lastIndex)
            }
        } catch(cancelled:CancellationException) { throw cancelled }
        catch(_:Exception) { messages=emptyList(); readError="Chat unavailable." }
    }
    LaunchedEffect(owner,room,refresh,polling,resumed,pushed!=null) {
        if (!resumed) { messages=emptyList(); return@LaunchedEffect }
        if (!polling || pushed!=null) return@LaunchedEffect
        messages=emptyList()
        // Give the shared socket time to deliver its initial scope snapshot.
        delay(REALTIME_SCOPE_FALLBACK_GRACE_MS)
        if (latestPushed != null) return@LaunchedEffect
        var backoff=5_000L
        while(true) {
            try {
                val atTail=messages.isEmpty() || (list.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: -1)>=messages.lastIndex-1
                val next=LiveChatApi.read(owner,room)
                currentCoroutineContext().ensureActive()
                if (latestPushed != null) return@LaunchedEffect
                messages=next
                readError=""
                backoff=5_000L
                if(atTail && next.isNotEmpty()) list.scrollToItem(next.lastIndex)
            } catch(e:CancellationException) { throw e }
            catch(e:AccountError) {
                messages=emptyList()
                readError="Chat unavailable. Retry."
                if(e.status in setOf(401,403,404,503)) { polling=false; break }
                backoff=(backoff*2).coerceAtMost(60_000L)
            } catch(_:Exception) {
                messages=emptyList()
                readError="Chat disconnected."
                backoff=(backoff*2).coerceAtMost(60_000L)
            }
            delay(backoff)
        }
    }
    Column(modifier.fillMaxWidth()) {
        if (!immersive) Text("Live chat · Messages reviewed before public display",style=MaterialTheme.typography.labelMedium)
        else Text("Chat",style=MaterialTheme.typography.titleSmall)
        val presenceLabel=remember(pushed) {
            runCatching {
                val presence=JSONObject(pushed.orEmpty()).getJSONObject("presence")
                require(presence.getString("kind")=="connected_mobster_accounts")
                val band=presence.getJSONObject("band")
                val lower=band.getInt("minimum")
                require(lower>=5)
                val upper=if(band.isNull("maximum")) null else band.getInt("maximum")
                require(upper==null || upper>=lower)
                if(upper==null) "$lower+ connected" else "$lower–$upper connected"
            }.getOrNull()
        }
        presenceLabel?.let { Text(it,style=MaterialTheme.typography.labelSmall) }

        if(readError.isNotBlank()) {
            Text(readError,style=MaterialTheme.typography.bodySmall)
            TextButton(onClick={polling=true;refresh++}) {Text("Retry chat")}
        }
        LazyColumn(Modifier.weight(1f).fillMaxWidth(),state=list) {
            items(messages,key={it.id}) { msg ->
                if (immersive) {
                    var menu by remember(msg.id) { mutableStateOf(false) }
                    Row(Modifier.fillMaxWidth().padding(vertical=3.dp),verticalAlignment=Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(msg.name.ifBlank {"Mobster member"}+if(msg.pending) " · Only you can see this" else "",
                                style=MaterialTheme.typography.labelSmall,fontWeight=FontWeight.SemiBold,
                                maxLines=1,overflow=TextOverflow.Ellipsis)
                            MobsterEntityText(msg.body,owner=owner,style=MaterialTheme.typography.bodySmall,allowUrls=false)
                        }
                        Box {
                            IconButton(onClick={menu=true},enabled=!busy,modifier=Modifier.size(48.dp)) {
                                Icon(Icons.Outlined.MoreVert,"Chat message options")
                            }
                            DropdownMenu(expanded=menu,onDismissRequest={menu=false}) {
                                if (msg.authorId==owner) DropdownMenuItem(text={Text("Remove")},onClick={
                                    menu=false
                                    busy=true
                                    scope.launch {
                                        try {
                                            LiveChatApi.remove(owner,room,msg.id)
                                            messages=messages.filterNot { it.id==msg.id }
                                            refresh++
                                        } catch(e:CancellationException) {throw e}
                                        catch(_:Exception) {writeError="Removal not confirmed. Retry."}
                                        finally {busy=false}
                                    }
                                })
                                else if(!msg.pending) DropdownMenuItem(text={Text("Report")},enabled=polling,
                                    onClick={menu=false;reportId=msg.id;reportReason=null})
                            }
                        }
                    }
                } else Column(Modifier.fillMaxWidth().padding(vertical=4.dp)) {
                    Text(msg.name.ifBlank {"Mobster member"} + if(msg.pending) " · Only you can see this" else "",
                        style=MaterialTheme.typography.labelMedium)
                    MobsterEntityText(msg.body,owner=owner,allowUrls=false)
                    if(msg.authorId==owner) TextButton(enabled=!busy,onClick={
                        busy=true
                        scope.launch {
                            try {
                                LiveChatApi.remove(owner,room,msg.id)
                                messages=messages.filterNot { it.id==msg.id }
                                refresh++
                            } catch(e:CancellationException) {throw e}
                            catch(_:Exception) {writeError="Removal not confirmed. Retry."}
                            finally {busy=false}
                        }
                    }) {Text("Remove")}
                    else if(!msg.pending) TextButton(enabled=!busy && polling,onClick={reportId=msg.id;reportReason=null}) {Text("Report")}
                }
            }
        }
        if(writeError.isNotBlank()) Text(writeError,style=MaterialTheme.typography.bodySmall)
        Row(Modifier.fillMaxWidth()) {
            MobsterEntityOutlinedField(text,{text=it},owner=owner,maxLength=300,enabled=!busy && draft==null,
                modifier=Modifier.weight(1f),singleLine=true,placeholder={Text("Send a message")},
                shape=androidx.compose.foundation.shape.RoundedCornerShape(24.dp))
            TextButton(enabled=!busy && polling && (draft!=null || text.isNotBlank()),onClick={
                val pending=draft ?: (UUID.randomUUID().toString() to text.trim())
                draft=pending
                busy=true
                writeError=""
                scope.launch {
                    try {
                        LiveChatApi.send(owner,room,pending.first,pending.second)
                        draft=null
                        text=""
                        refresh++
                    } catch(e:CancellationException) {throw e}
                    catch(_:Exception) {writeError="Send not confirmed. Retry the same message."}
                    finally {busy=false}
                }
            }) {Text(if(draft==null) "Send" else "Retry")}
        }
        if(draft!=null) TextButton(enabled=!busy,onClick={draft=null;text="";refresh++}) {Text("Clear pending request")}
    }
    reportId?.let { mid ->
        AlertDialog(onDismissRequest={if(!busy) reportId=null},title={Text("Report chat message")},
            text={Column {
                Text("Reports are private and reviewed independently.")
                listOf("spam" to "Spam","harassment" to "Harassment","sexual_content" to "Sexual content",
                    "violence" to "Violence","other" to "Other").forEach { (key,label) ->
                    Row {
                        RadioButton(selected=reportReason==key,enabled=!busy,onClick={reportReason=key})
                        TextButton(enabled=!busy,onClick={reportReason=key}) {Text(label)}
                    }
                }
            }},
            confirmButton={TextButton(enabled=!busy && polling && reportReason!=null,onClick={
                val reason=reportReason ?: return@TextButton
                busy=true
                writeError=""
                scope.launch {
                    try {
                        LiveChatApi.report(owner,room,mid,reason)
                        reportId=null
                        reportReason=null
                        writeError="Report submitted."
                    } catch(e:CancellationException) {throw e}
                    catch(_:Exception) {reportId=null;writeError="Report not confirmed. Retry if the message is still available."}
                    finally {busy=false}
                }
            }) {Text("Submit")}},
            dismissButton={TextButton(enabled=!busy,onClick={reportId=null}) {Text("Cancel")}})
    }
}
