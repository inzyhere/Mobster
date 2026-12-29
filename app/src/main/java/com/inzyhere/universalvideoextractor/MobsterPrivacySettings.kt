package com.inzyhere.universalvideoextractor

import androidx.activity.compose.LocalActivity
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
    var requests by remember {mutableStateOf(emptyList<JSONObject>())}
    var busy by remember {mutableStateOf(false)}
    var error by remember {mutableStateOf(false)}
    var confirm by remember {mutableStateOf<String?>(null)}
    val revision=MobsterRealtimeRevision(owner,"relationships","profile")
    suspend fun load() {
        privacy=MobsterSession.authenticated("GET","/me/privacy",expectedId=owner)
        requests=MobsterSession.authenticated("GET","/me/follow-requests?limit=50",expectedId=owner)
            .getJSONArray("items").objects()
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
    Column(Modifier.fillMaxSize()) {
        CreationHeader("Account privacy",close)
        if(busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if(error) TextButton(onClick={run{}}){Text("Couldn't verify account settings · Retry")}
        privacy?.let { p ->
            val private=p.getString("accountMode")=="private"
            val accept=p.getBoolean("allowMessageRequests")
            ListItem(headlineContent={Text("Private account")},supportingContent={
                Text("Only approved followers can see your content. Your current followers keep access.")
            },trailingContent={Switch(private,{confirm="privacy"},enabled=!busy)})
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
                            val mode=if(action=="privacy") !private else private
                            MobsterSession.authenticated("PATCH","/me/privacy",JSONObject()
                                .put("accountMode",if(mode)"private" else "public")
                                .put("allowMessageRequests",if(action=="requests") !accept else accept)
                                .put("expectedRevision",p.getLong("revision")),owner)
                            MobsterSocial.revision++
                        }
                    }){Text("Continue")}})
            }
        }
        Text("Follow requests",Modifier.padding(16.dp),style=MaterialTheme.typography.titleMedium)
        if(!busy && requests.isEmpty() && !error) Text("No pending requests",Modifier.padding(horizontal=16.dp))
        LazyColumn {
            items(requests,key={it.getString("accountId")}) { user ->
                ListItem(headlineContent={Text("@"+user.getString("username"))},trailingContent={
                    Row {
                        listOf("approve","decline").forEach { action ->
                            TextButton(enabled=!busy,onClick={run {
                                MobsterSession.authenticated("POST","/me/follow-requests/"+user.getString("accountId")+
                                    "/"+action,JSONObject(),owner)
                            }}){Text(action.replaceFirstChar { it.uppercaseChar() })}
                        }
                    }
                })
            }
        }
    }
}
