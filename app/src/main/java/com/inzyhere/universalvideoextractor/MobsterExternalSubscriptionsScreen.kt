package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
internal fun MobsterExternalSubscriptionsScreen(owner:String,onBack:()->Unit) {
    val state by MobsterExternalSubscriptions.state.collectAsState()
    val account by MobsterSession.accountId.collectAsState()
    val scope=rememberCoroutineScope()
    var busy by remember(owner) { mutableStateOf<String?>(null) }
    var error by remember(owner) { mutableStateOf(false) }
    LaunchedEffect(owner) { MobsterExternalSubscriptions.refresh(owner) }
    LaunchedEffect(account) { if(account!=owner) onBack() }
    val entries=state.entries.takeIf { state.owner==owner && account==owner }.orEmpty()
    Column(Modifier.fillMaxSize().padding(MobsterSpacing.md)) {
        Row(Modifier.fillMaxWidth(),verticalAlignment=Alignment.CenterVertically) {
            MobsterBackAction(onBack)
            Text("Subscriptions",style=MaterialTheme.typography.titleLarge)
        }
        if(error) Text("Could not update subscription.",color=MaterialTheme.colorScheme.error)
        if(entries.isEmpty()) Text("Follow external creators from the feed.")
        LazyColumn(Modifier.weight(1f)) {
            items(entries,key={it.key}) { entry ->
                Row(Modifier.fillMaxWidth().padding(vertical=MobsterSpacing.sm),
                    verticalAlignment=Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(entry.name,style=MaterialTheme.typography.bodyLarge)
                        Text(entry.key.substringBefore(':'),style=MaterialTheme.typography.bodySmall)
                    }
                    TextButton(enabled=busy==null,onClick={
                        busy=entry.key
                        error=false
                        scope.launch {
                            try { MobsterExternalSubscriptions.change(owner,entry.key,entry.name,false) }
                            catch(cancelled:CancellationException) { throw cancelled }
                            catch(_:Exception) { error=true }
                            finally { busy=null }
                        }
                    }) { Text(if(busy==entry.key) "…" else "Unfollow") }
                }
            }
        }
    }
}
