package com.inzyhere.universalvideoextractor

import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalActivity
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import kotlinx.coroutines.*
import org.json.JSONObject
import java.util.UUID

@Composable
internal fun MobsterMessageInbox(owner:String, close:()->Unit) {
    val context=LocalContext.current
    val activity=LocalActivity.current
    val scope=rememberCoroutineScope()
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    var crypto by remember {mutableStateOf<MobsterMessagingCrypto?>(null)}
    var deviceState by remember {mutableStateOf("loading")}
    var devices by remember {mutableStateOf(emptyList<JSONObject>())}
    var list by remember {mutableStateOf(emptyList<JSONObject>())}
    var thread by remember {mutableStateOf<JSONObject?>(null)}
    var history by remember {mutableStateOf(emptyList<JSONObject>())}
    var verify by remember {mutableStateOf<List<Int>?>(null)}
    var historyTransferEnabled by remember {mutableStateOf(false)}
    var deviceLinkingEnabled by remember {mutableStateOf(false)}
    var transferTarget by remember {mutableStateOf<String?>(null)}
    var transferStatus by remember {mutableStateOf("")}
    var encryptedUnavailable by remember {mutableIntStateOf(0)}
    var mode by remember {mutableStateOf("conversations")}
    var error by remember {mutableStateOf("")}
    var busy by remember {mutableStateOf(false)}
    var version by remember {mutableIntStateOf(0)}
    var selectedPeer by remember { mutableStateOf(MobsterSocial.peer) }
    val revision=MobsterRealtimeRevision(owner,"notifications","relationships")
    fun run(operation:suspend ()->Unit) {
        if(busy)return
        busy=true
        error=""
        scope.launch {
            try {operation();version++}
            catch(e:CancellationException){throw e}
            catch(_:Exception){error="Couldn't complete this action. Verify your devices and try again."}
            finally {busy=false}
        }
    }
    suspend fun get(path:String)=MobsterSession.authenticated("GET","/dm/$path",expectedId=owner)
    LaunchedEffect(owner) {
        try {
            val engine=withContext(Dispatchers.IO){MobsterMessagingCrypto(context.applicationContext,owner)}
            crypto=engine
            awaitCancellation()
        } catch(e:CancellationException){throw e}
        catch(_:Exception){error="Your secure message storage could not be opened."}
        finally { crypto?.close() }
    }
    LaunchedEffect(crypto,version,thread,mode,revision,lifecycle) {
        val engine=crypto?:return@LaunchedEffect
        if(!lifecycle.isAtLeast(Lifecycle.State.RESUMED)) return@LaunchedEffect
        while(isActive) {
            try {
                val deviceResponse=get("devices")
                devices=deviceResponse.getJSONArray("items").objects()
                historyTransferEnabled=deviceResponse.optBoolean("historyTransferEnabled")
                deviceLinkingEnabled=deviceResponse.optBoolean("deviceLinkingEnabled")
                deviceState=devices.firstOrNull { it.getBoolean("current") && it.getString("deviceId")==engine.id }
                    ?.getString("state")?:"new"
                if(deviceState!="new" && (mode=="devices" || deviceState=="pending")) {
                    if(deviceLinkingEnabled) verify=withContext(Dispatchers.IO){engine.verifyStep()}
                } else if(deviceState=="verified") {
                    val target=selectedPeer
                    if(target!=null && thread==null) {
                        thread=MobsterSession.authenticated("POST","/dm/conversations",JSONObject().put("peerId",target),owner)
                            .put("peerId",target)
                        selectedPeer=null
                    }
                    encryptedUnavailable=withContext(Dispatchers.IO){engine.sync()}
                    val id=thread?.optString("conversationId")
                    if(id!=null) history=withContext(Dispatchers.IO){engine.history(id)}
                    else list=get(mode).getJSONArray("items").objects()
                }
                error=""
            } catch(e:CancellationException){throw e}
            catch(_:Exception){error="Messages unavailable. Check your connection or account permissions."}
            delay(if(mode=="devices" || deviceState=="pending")2500 else 15000)
        }
    }
    val active=thread
    fun back() {
        if(active!=null && MobsterSocial.peer==null){thread=null;history=emptyList()}
        else if(mode!="conversations") mode="conversations" else {
            MobsterSocial.reference=null
            MobsterSocial.mention=false
            MobsterSocial.peer=null
            close()
        }
    }
    BackHandler {back()}
    transferTarget?.let { target ->
        AlertDialog(onDismissRequest={transferTarget=null},title={Text("Transfer encrypted message history?")},
            text={Text("Only the selected verified device can read this transfer. No password or private identity is sent.")},
            confirmButton={TextButton(onClick={
                transferTarget=null
                run {
                    confirmSocialChange(requireNotNull(activity),owner)
                    withContext(Dispatchers.IO){requireNotNull(crypto).sendHistory(target)}
                    transferStatus="Encrypted history is ready on the selected device."
                }
            }){Text("Transfer")}},dismissButton={TextButton(onClick={transferTarget=null}){Text("Cancel")}})
    }
    Column(Modifier.fillMaxSize().imePadding()) {
        CreationHeader(if(active!=null) active.optString("username","Conversation") else "Messages",::back)
        if(busy || deviceState=="loading") LinearProgressIndicator(Modifier.fillMaxWidth())
        if(error.isNotBlank()) TextButton(onClick={version++}) { Text("$error Retry") }
        if(encryptedUnavailable>0) TextButton(onClick={version++}) { Text("$encryptedUnavailable encrypted messages not readable yet. Retry") }
        when {
            deviceState=="new" -> {
                Text("Verify this device to use private messages. Existing history needs a trusted device.",Modifier.padding(16.dp))
                Button(onClick={run {
                    confirmSocialChange(requireNotNull(activity),owner)
                    withContext(Dispatchers.IO){requireNotNull(crypto).enroll()}
                }},enabled=!busy,modifier=Modifier.padding(horizontal=16.dp)) {Text("Set up messages")}
            }
            deviceState=="pending" || mode=="devices" -> {
                Text("Open Linked devices on a trusted device. Compare all three numbers before confirming.",
                    Modifier.padding(16.dp))
                verify?.let { numbers ->
                    Text(numbers.joinToString("   "),Modifier.padding(16.dp),style=MaterialTheme.typography.titleLarge)
                    Button(onClick={run {
                        if(deviceState=="verified") confirmSocialChange(requireNotNull(activity),owner)
                        verify=withContext(Dispatchers.IO){crypto?.verifyStep(true)}
                    }}){Text("Numbers match")}
                }
                if(transferStatus.isNotBlank()) Text(transferStatus,Modifier.padding(horizontal=16.dp))
                if(historyTransferEnabled && deviceState=="verified") TextButton(onClick={run {
                    withContext(Dispatchers.IO){requireNotNull(crypto).receiveHistory()}
                    transferStatus="Available encrypted history imported."
                }},enabled=!busy){Text("Receive history")}
                for(row in devices) {
                    val key=row.getString("deviceId")
                    ListItem(headlineContent={Text(if(row.getBoolean("current")) "This device" else key.take(8))},
                        supportingContent={Text(row.getString("state"))},
                        trailingContent={
                            if(!row.getBoolean("current") && deviceState=="verified") {
                                if(row.getString("state")=="pending") {
                                    if(deviceLinkingEnabled) TextButton(onClick={run {
                                        withContext(Dispatchers.IO){crypto?.startVerification(key)}
                                    }}){Text("Verify")}
                                } else Column {
                                    if(historyTransferEnabled) TextButton(onClick={transferTarget=key},enabled=!busy){Text("Send history")}
                                    TextButton(onClick={run {
                                        confirmSocialChange(requireNotNull(activity),owner)
                                        MobsterSession.authenticated("DELETE","/dm/devices/$key",expectedId=owner)
                                    }}){Text("Revoke")}
                                }
                            }
                        })
                }
            }
            active!=null -> key(active.getString("conversationId")) {
                val conversation=active.getString("conversationId")
                val peer=active.getString("peerId")
                var draft by remember {mutableStateOf("")}
                val messages=rememberLazyListState()
                LaunchedEffect(history.size) {if(history.isNotEmpty())messages.scrollToItem(history.lastIndex)}
                LazyColumn(Modifier.weight(1f).fillMaxWidth(),state=messages,contentPadding=PaddingValues(16.dp),
                    verticalArrangement=Arrangement.spacedBy(8.dp)) {
                    items(history,key={it.getString("messageId")}) { msg ->
                        Row(Modifier.fillMaxWidth(),horizontalArrangement=if(msg.optString("sender")=="@$owner:mobster.online")
                            Arrangement.End else Arrangement.Start) {
                            Surface(color=MaterialTheme.colorScheme.surfaceVariant,shape=MaterialTheme.shapes.medium) {
                                Column(Modifier.widthIn(max=300.dp).padding(12.dp)) {
                                    if(msg.has("storySegmentId")) {
                                        var label by remember {mutableStateOf("Story unavailable")}
                                        var creator by remember { mutableStateOf<String?>(null) }
                                        LaunchedEffect(revision) {
                                            val id=UUID.fromString(msg.getString("storySegmentId"))
                                            try {
                                                val segment=MobsterSession.authenticated("GET","/stories/segments/$id",expectedId=owner)
                                                creator=segment.optString("creatorId").takeIf { it.isNotBlank() }
                                                label=if(creator!=null && segment.has("segmentId")) "View Story" else "Story unavailable"
                                                delay((java.time.Instant.parse(segment.getString("expiresAt")).toEpochMilli()-
                                                    System.currentTimeMillis()).coerceAtLeast(0))
                                                label="Story unavailable";creator=null
                                            } catch(e:CancellationException){throw e} catch(_:Exception){label="Story unavailable";creator=null}
                                        }
                                        if(creator==null) Text(label,style=MaterialTheme.typography.bodySmall)
                                        else TextButton(onClick={creator?.let { MobsterSocial.openStory(it,msg.getString("storySegmentId")) }}) { Text(label) }
                                    }
                                    MobsterEntityText(msg.getString("text"),owner=owner)
                                }
                            }
                        }
                    }
                }
                if(mode=="requests" && active.getString("state")=="request") Row {
                    for(action in listOf("accept","decline")) TextButton(onClick={run {
                        MobsterSession.authenticated("POST","/dm/conversations/$conversation/$action",JSONObject(),owner)
                        mode="conversations";thread=null;history=emptyList()
                    }}) {Text(action.replaceFirstChar { it.uppercaseChar() })}
                } else Row(Modifier.fillMaxWidth().padding(8.dp)) {
                    OutlinedTextField(draft,{if(it.length<=2000)draft=it},modifier=Modifier.weight(1f),
                        placeholder={Text(if(MobsterSocial.mention)"Mention in your Story" else if(MobsterSocial.reference!=null)"Reply privately" else "Message")},maxLines=4)
                    TextButton(enabled=draft.isNotBlank() && !busy,onClick={run {
                        val text=draft
                        withContext(Dispatchers.IO){requireNotNull(crypto).send(conversation,peer,text,MobsterSocial.reference,mention=MobsterSocial.mention)}
                        draft=""
                        MobsterSocial.reference=null
                        MobsterSocial.mention=false
                    }}) {Text("Send")}
                }
                TextButton(onClick={run {
                    MobsterSession.authenticated("POST","/me/block",JSONObject().put("targetId",peer).put("blocked",true),owner)
                    close()
                }}){Text("Block account")}
            }
            deviceState=="verified" -> {
                Row {
                    TextButton(onClick={mode=if(mode=="requests")"conversations" else "requests";list=emptyList()}){
                        Text(if(mode=="requests")"Inbox" else "Requests")}
                    TextButton(onClick={mode="devices"}){Text("Linked devices")}
                }
                if(list.isEmpty() && error.isEmpty()) Text("No messages yet",Modifier.padding(16.dp))
                LazyColumn {
                    items(list,key={it.getString("conversationId")}) { item ->
                        ListItem(headlineContent={Text("@"+item.optString("username"))},
                            modifier=Modifier.clickable{history=emptyList();thread=item})
                    }
                }
            }
        }
    }
}
