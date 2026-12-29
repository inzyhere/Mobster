package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun MobsterNativeAccountSearch(owner: String, onBack: () -> Unit,
    embeddedQuery: String? = null, embeddedSubmitGeneration: Int = 0,
    onEmbeddedProfileVisibility: (Boolean) -> Unit = {},
    onSelectAccount: ((String) -> Unit)? = null) {
    val embedded = embeddedQuery != null
    val context = LocalContext.current
    var query by rememberSaveable(owner) { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    var rows by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var busy by remember(owner) { mutableStateOf(false) }
    var searched by remember(owner) { mutableStateOf(false) }
    var error by remember(owner) { mutableStateOf("") }
    var lastEmbeddedGeneration by remember(owner) { mutableIntStateOf(-1) }
    val normalized = (embeddedQuery ?: query).trim().removePrefix("@").lowercase()
    val valid = normalized.matches(Regex("[a-z0-9_]{3,32}")) && !normalized.startsWith("m_")
    suspend fun find(value: String) {
        busy = true
        error = ""
        rows = emptyList()
        searched = false
        try {
            val result = MobsterSession.authenticated("POST", "/community/accounts/search",
                JSONObject().put("query", value), expectedId = owner)
            if (MobsterSession.accountId.value == owner) {
                val array = result.getJSONArray("items")
                rows = List(array.length()) { array.getJSONObject(it) }
                searched = true
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { error = "Could not find accounts. Try again." }
        finally { busy = false }
    }
    LaunchedEffect(owner, embedded) { if (embedded) onEmbeddedProfileVisibility(false) }
    LaunchedEffect(owner, embedded, embeddedSubmitGeneration) {
        if (!embedded || embeddedSubmitGeneration <= 0 || lastEmbeddedGeneration == embeddedSubmitGeneration) return@LaunchedEffect
        if (valid) {
            find(normalized)
        } else {
            rows = emptyList()
            searched = true
            error = "Enter at least three valid username characters."
        }
        lastEmbeddedGeneration = embeddedSubmitGeneration
    }
    Column(Modifier.fillMaxSize().padding(MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (!embedded) {
            MobsterV3SocialHeader("Find people", onBack)
            TextField(query, { query = it.take(33); searched = false; rows = emptyList(); error = "" },
                enabled = !busy, singleLine = true, modifier = Modifier.fillMaxWidth(),
                label = { Text("Username") }, placeholder = { Text("@username") })
            Text("Search by at least three username characters. Up to 30 matching accounts.",
                style = MaterialTheme.typography.bodySmall)
            Button(enabled = valid && !busy, onClick = {
                val value = normalized
                scope.launch { find(value) }
            }) { Text("Find people") }
        } else if (!searched && !busy && error.isBlank()) {
            Text("Search by username to find people.", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) MobsterStateMessage("Could not find people", error)
        if (searched && !busy && error.isBlank() && rows.isEmpty())
            MobsterStateMessage("No matching accounts", "Try another username.", scene = MbScene.EMPTY_SEARCH)
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(rows, key = { it.getString("accountId") }) { row ->
                val target=row.getString("accountId")
                if(onSelectAccount!=null && target==owner) return@items
                MobsterV3AccountRow(owner, row.optString("displayName"),
                    row.optString("username").takeIf { it.isNotBlank() }?.let { "@$it" }.orEmpty(),
                    avatarAsset = row.optString("avatarAssetId").takeIf { it.isNotBlank() && it != "null" },
                    onClick = { if(onSelectAccount!=null) onSelectAccount(target) else openMobsterPublicProfile(context, owner, target) })
            }
        }
    }
}
