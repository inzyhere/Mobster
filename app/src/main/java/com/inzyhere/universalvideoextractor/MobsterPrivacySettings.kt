package com.inzyhere.universalvideoextractor

import androidx.activity.compose.LocalActivity
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalContext
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.*
import org.json.JSONObject

internal suspend fun confirmSocialChange(activity:android.app.Activity,owner:String) {
    val client=MobsterAccountClient(activity)
    client.confirm(client.passkeySignIn(),owner)
}

@Composable
internal fun MobsterPrivacySettings(owner:String,close:()->Unit) {
    val scope=rememberCoroutineScope()
    val activity=LocalActivity.current
    var privacy by remember {mutableStateOf<JSONObject?>(null)}
    var requestsOpen by remember(owner) { mutableStateOf(false) }
    var busy by remember {mutableStateOf(false)}
    var error by remember {mutableStateOf(false)}
    var confirm by remember {mutableStateOf<String?>(null)}
    val revision=MobsterRealtimeRevision(owner,"relationships","profile")
    suspend fun load() {
        privacy=MobsterSession.authenticated("GET","/me/privacy",expectedId=owner)

    }
    fun run(operation:suspend ()->Unit) {
        if(busy) return
        busy=true
        error=false
        scope.launch {
            try {operation();load()}
            catch(e:CancellationException){throw e}
            catch(_:Exception){error=true}
            finally {busy=false}
        }
    }
    LaunchedEffect(revision){run{}}
    if(requestsOpen) {
        BackHandler { requestsOpen=false }
        MobsterFollowRequestsScreen(owner) { requestsOpen=false }
        return
    }
    Column(Modifier.fillMaxSize()) {
        CreationHeader("Account privacy",close)
        if(busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if(error) TextButton(onClick={run{}}){Text("Couldn't verify account settings · Retry")}
        privacy?.let { p ->
            val private=p.getString("accountMode")=="private"
            val accept=p.getBoolean("allowMessageRequests")
            val enrollment=p.optBoolean("privateEnrollment",false)
            val pending=p.optString("privatePendingUntil").takeUnless { it.isBlank() || it=="null" }
                ?.let { runCatching { java.time.Instant.parse(it).toEpochMilli() }.getOrNull() }
            var now by remember(pending) { mutableLongStateOf(System.currentTimeMillis()) }
            LaunchedEffect(pending) {
                while(pending!=null && now<pending) { delay(1000); now=System.currentTimeMillis() }
            }
            val seconds=(pending?.let { ((it-now+999)/1000).coerceAtLeast(0) } ?: 0L)
            val waiting=pending!=null && seconds>0
            ListItem(headlineContent={Text("Private account")},supportingContent={
                Text("Only approved followers can see your content. Your current followers keep access.")
            },trailingContent={Switch(private,{confirm="privacy"},enabled=!busy && !waiting && (private || enrollment))})
            if(pending!=null && !private) ListItem(headlineContent={
                Text(if(waiting) "Preparing private account" else "Confirm private account")
            }, supportingContent={
                Text(if(waiting) "Account remains public until existing media links expire. Try again in ${seconds/60}m ${seconds%60}s."
                    else "Previous media links have expired. Confirm to make your account private.")
            }, trailingContent={
                Column {
                    if(!waiting && enrollment) TextButton(enabled=!busy,onClick={confirm="privacy"}) { Text("Confirm") }
                    TextButton(enabled=!busy,onClick={confirm="cancelPrivacy"}) { Text("Cancel") }
                }
            })
            if(MobsterSocial.messages) ListItem(headlineContent={Text("Allow message requests")},
                supportingContent={Text(if(private)"From approved followers" else "From other signed-in accounts")},
                trailingContent={Switch(accept,{confirm="requests"},enabled=!busy)})
            confirm?.let { action ->
                AlertDialog(onDismissRequest={confirm=null},title={Text("Confirm this change")},
                    text={Text("Use your passkey to update who can see your content or contact you.")},
                    dismissButton={TextButton(onClick={confirm=null}){Text("Cancel")}},
                    confirmButton={TextButton(onClick={
                        confirm=null
                        run {
                            confirmSocialChange(requireNotNull(activity),owner)
                            val mode=when(action) {
                                "privacy" -> !private
                                "cancelPrivacy" -> false
                                else -> private
                            }
                            MobsterSession.authenticated("PATCH","/me/privacy",JSONObject()
                                .put("accountMode",if(mode)"private" else "public")
                                .put("allowMessageRequests",if(action=="requests") !accept else accept)
                                .put("expectedRevision",p.getLong("revision")),owner)
                            MobsterSocial.revision++
                        }
                    }){Text("Continue")}})
            }
        }
        ListItem(headlineContent={Text("Follow requests")},
            supportingContent={Text("Approve or decline people who want to follow you.")},
            modifier=Modifier.clickable { requestsOpen=true })
    }
}

/** One screen shared by notifications and account privacy. No separate model or
 * permission inference: every request is fetched and mutated by the owner API. */
@Composable
internal fun MobsterFollowRequestsScreen(owner:String,close:()->Unit) {
    val context=LocalContext.current
    val scope=rememberCoroutineScope()
    val generation by MobsterSession.sessionGeneration.collectAsState()
    val revision=MobsterRealtimeRevision(owner,"relationships","notifications")
    var requests by remember(owner,generation) {mutableStateOf(emptyList<JSONObject>())}
    var cursor by remember(owner,generation) {mutableStateOf<String?>(null)}
    var busy by remember(owner,generation) {mutableStateOf(false)}
    var error by remember(owner,generation) {mutableStateOf(false)}
    fun current()=MobsterSession.accountId.value==owner && MobsterSession.sessionGeneration.value==generation
    suspend fun load(next:String?=null) {
        val page=MobsterSession.authenticated("GET","/me/follow-requests?limit=50&cursorVersion=2"+
            (next?.let { "&cursor="+android.net.Uri.encode(it) } ?: ""), expectedId=owner)
        if (!current()) return
        val rows=page.getJSONArray("items").objects()
        requests=if(next==null) rows else (requests+rows).distinctBy { it.getString("accountId") }
        cursor=page.optString("nextCursor").takeUnless { it.isBlank() || it=="null" || it==next }
    }
    fun run(operation:suspend ()->Unit) {
        if(busy || !current()) return
        busy=true;error=false
        scope.launch {
            try { operation() }
            catch(e:CancellationException){throw e}
            catch(_:Exception){error=true}
            finally {busy=false}
        }
    }
    LaunchedEffect(owner,generation) {
        try { busy=true; load() }
        catch(e:CancellationException){throw e}
        catch(_:Exception){error=true}
        finally {busy=false}
    }
    MobsterRealtimeRefresh(owner,revision,busy,initialApplied=revision) { run { load() } }
    Column(Modifier.fillMaxSize()) {
        CreationHeader("Follow requests",close)
        if(busy && requests.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth())
        if(error) TextButton(onClick={run { load() }}){Text("Couldn't load follow requests · Retry")}
        if(!busy && requests.isEmpty() && !error) Text("No pending requests",Modifier.padding(16.dp))
        LazyColumn(Modifier.weight(1f)) {
            items(requests,key={it.getString("accountId")}) { user ->
                val id=user.getString("accountId")
                val name=user.optString("displayName").ifBlank { user.getString("username") }
                val avatar=user.optString("avatarAssetId").takeUnless { it.isBlank() || it=="null" }
                Row(Modifier.fillMaxWidth().padding(12.dp),verticalAlignment=Alignment.CenterVertically,
                    horizontalArrangement=Arrangement.spacedBy(8.dp)) {
                    Box(Modifier.clickable { openMobsterPublicProfile(context,owner,id) }) {
                        MobsterProfileAvatar(owner,avatar,size=44.dp)
                    }
                    Column(Modifier.weight(1f).clickable { openMobsterPublicProfile(context,owner,id) }) {
                        Text(name,style=MaterialTheme.typography.bodyLarge,maxLines=1)
                        Text("@"+user.getString("username"),style=MaterialTheme.typography.bodySmall,maxLines=1)
                    }
                    Button(enabled=!busy,onClick={run {
                        MobsterSession.authenticated("POST","/me/follow-requests/$id/approve",JSONObject(),owner)
                        load()
                    }}) { Text("Confirm") }
                    TextButton(enabled=!busy,onClick={run {
                        MobsterSession.authenticated("POST","/me/follow-requests/$id/decline",JSONObject(),owner)
                        load()
                    }}) { Text("Delete") }
                }
            }
            if(cursor!=null) item {
                TextButton(enabled=!busy,onClick={run { load(cursor) }}) { Text("Load more") }
            }
        }
    }
}
