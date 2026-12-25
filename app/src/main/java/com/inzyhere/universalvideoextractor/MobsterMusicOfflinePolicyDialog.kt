package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.UUID

/** Owner-only policy control, shown from My uploads. No automatic rights declaration. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterMusicOfflinePolicyDialog(owner: String, asset: String, onDismiss: () -> Unit) {
    val scope = rememberCoroutineScope()
    val account by MobsterSession.accountId.collectAsState()
    var status by remember(owner, asset) { mutableStateOf<JSONObject?>(null) }
    var busy by remember(owner, asset) { mutableStateOf(true) }
    var error by remember(owner, asset) { mutableStateOf("") }
    var evidence by remember(owner, asset) { mutableStateOf("") }
    var attested by remember(owner, asset) { mutableStateOf(false) }
    var confirmRevoke by remember(owner, asset) { mutableStateOf(false) }
    val requestIds = remember(owner, asset) { mutableMapOf<String, String>() }
    val path = "/music/tracks/$asset/download-policy"

    suspend fun refresh() {
        val result = MobsterSession.authenticated("GET", path, expectedId = owner)
        check(result.optString("contentId") == asset)
        if (MobsterSession.accountId.value == owner) status = result
    }
    fun execute(body: JSONObject?) {
        if (busy || MobsterSession.accountId.value != owner) return
        busy = true
        error = ""
        scope.launch {
            try {
                if (body != null) MobsterSession.authenticated("POST", path, body, expectedId = owner)
                refresh()
                if (body != null) requestIds.clear()
                confirmRevoke = false
            } catch (e: CancellationException) { throw e }
            catch (e: AccountError) {
                status = null
                error = if (e.status == 503) "Listener downloads are not enabled yet." else "Could not confirm permission. Refresh."
            } catch (_: Exception) {
                status = null
                error = "Could not confirm permission. Refresh."
            } finally { busy = false }
        }
    }
    LaunchedEffect(owner, asset) {
        try { refresh() }
        catch (e: CancellationException) { throw e }
        catch (e: AccountError) { error = if (e.status == 503) "Listener downloads are not enabled yet." else "Permission unavailable." }
        catch (_: Exception) { error = "Permission unavailable." }
        finally { busy = false }
    }
    if (account != owner) {
        LaunchedEffect(account) { onDismiss() }
        return
    }
    val state = status?.optString("state").orEmpty()
    val canRequest = state in setOf("not_requested","rejected","revoked")
    val canRevoke = state in setOf("pending","approved")
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true,
        confirmValueChange = { next -> !busy || next != SheetValue.Hidden })
    ModalBottomSheet(onDismissRequest = { if (!busy) onDismiss() }, sheetState = sheetState,
        containerColor = MaterialTheme.colorScheme.background.copy(alpha = .97f),
        contentColor = MaterialTheme.colorScheme.onBackground) {
            Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp, vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text("Listener downloads", style = MaterialTheme.typography.titleLarge)
                if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (error.isNotBlank()) Text(error,color = MaterialTheme.colorScheme.error)
                if (status != null) Text(when (state) {
                    "approved" -> "Approved for eligible listeners"
                    "pending" -> "Awaiting independent review"
                    "rejected" -> "Request rejected"
                    "revoked" -> "Permission revoked"
                    else -> "Not requested"
                })
                status?.optString("reviewNote")?.takeIf { it.isNotBlank() && it != "null" }?.let { Text(it) }
                if (canRequest) {
                    OutlinedTextField(evidence, { evidence = it.take(2000) }, enabled = !busy,
                        label = { Text("Distribution rights evidence") }, maxLines = 4)
                    Row {
                        Checkbox(checked = attested, onCheckedChange = { attested = it }, enabled = !busy)
                        Text("I have the right to distribute permanent offline copies to signed-in listeners.")
                    }
                }
                if (confirmRevoke) Text("Stop issuing new download grants? Existing links may remain valid briefly, and saved files cannot be remotely deleted.")
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
            when {
                canRequest -> Button(enabled = !busy && attested && evidence.isNotBlank(),onClick = {
                    val detail = evidence.trim()
                    val id = requestIds.getOrPut(detail) { UUID.randomUUID().toString() }
                    execute(JSONObject().put("action","request").put("permissionId",id)
                        .put("evidence",detail).put("attested",true))
                }) { Text("Request approval") }
                canRevoke -> TextButton(enabled = !busy,onClick = {
                    if (!confirmRevoke) confirmRevoke = true
                    else execute(JSONObject().put("action","revoke").put("permissionId",status?.getString("permissionId")))
                }) { Text(if (confirmRevoke) "Confirm revoke" else "Revoke") }
                else -> TextButton(enabled = !busy,onClick = { execute(null) }) { Text("Refresh") }
            }
            TextButton(enabled = !busy,onClick = onDismiss) { Text("Close") }
                }
            }
    }
}
