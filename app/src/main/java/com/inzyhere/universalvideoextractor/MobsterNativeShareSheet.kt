package com.inzyhere.universalvideoextractor

import android.content.Intent
import android.widget.Toast
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

/** Confirmed in-app sharing produces its own authorized recipient/creator notice.
 * Launching Android's chooser is not evidence of a completed share. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterNativeShareSheet(owner: String, postId: String, title: String, onDismiss: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val activeOwner by MobsterSession.accountId.collectAsState()
    if (activeOwner != owner) { LaunchedEffect(activeOwner) { onDismiss() }; return }
    var handle by remember(owner,postId) { mutableStateOf("") }
    var error by remember(owner,postId) { mutableStateOf("") }
    var sending by remember(owner,postId) { mutableStateOf(false) }
    ModalBottomSheet(onDismissRequest = { if (!sending) onDismiss() }, containerColor = MaterialTheme.colorScheme.background) {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement=Arrangement.spacedBy(12.dp)) {
            Text("Share", style=MaterialTheme.typography.titleLarge)
            Text("Send privately to someone who follows you on Mobster.", style=MaterialTheme.typography.bodyMedium)
            OutlinedTextField(handle,{ handle=it.take(33);error="" },label={Text("Username")},
                singleLine=true,modifier=Modifier.fillMaxWidth(),enabled=!sending)
            if(error.isNotBlank()) Text(error,color=MaterialTheme.colorScheme.error)
            Button(onClick={
                if(MobsterSession.accountId.value!=owner) return@Button
                sending=true
                scope.launch {
                    try {
                        val result=MobsterSession.authenticated("POST","/community/shares",
                            JSONObject().put("postId",postId).put("username",handle.trim().removePrefix("@")),expectedId=owner)
                        check(result.optBoolean("accepted"))
                        if(MobsterSession.accountId.value==owner) {
                            onDismiss()
                            Toast.makeText(context,"Shared on Mobster",Toast.LENGTH_SHORT).show()
                        }
                    } catch(cancelled:CancellationException) { throw cancelled }
                    catch(_:Exception) { error="Could not share. Check the username and follower relationship." }
                    finally { sending=false }
                }
            },enabled=!sending && handle.trim().removePrefix("@").matches(Regex("[A-Za-z0-9_]{3,32}")),
                modifier=Modifier.fillMaxWidth()) { Text(if(sending) "Sharing…" else "Send on Mobster") }
            TextButton(onClick={
                val link=BuildConfig.MOBSTER_ACCOUNT_API_URL.trimEnd('/')+"/post/"+postId
                val text=listOf(title,link).filter { it.isNotBlank() }.joinToString("\n")
                onDismiss()
                runCatching { context.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND)
                    .setType("text/plain").putExtra(Intent.EXTRA_TEXT,text),"Share post")) }
            },enabled=!sending) { Text("Share outside Mobster") }
        }
    }
}
