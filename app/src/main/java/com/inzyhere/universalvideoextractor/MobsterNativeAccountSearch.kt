package com.inzyhere.universalvideoextractor

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun MobsterNativeAccountSearch(owner: String, onBack: () -> Unit) {
    var target by remember(owner) { mutableStateOf<String?>(null) }
    var query by remember(owner) { mutableStateOf("") }
    target?.let { id ->
        BackHandler { target = null }
        key(id) { MobsterNativePublicProfile(owner, id, onBack = { target = null }) }
        return
    }
    val scope = rememberCoroutineScope()
    var rows by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var busy by remember(owner) { mutableStateOf(false) }
    var searched by remember(owner) { mutableStateOf(false) }
    var error by remember(owner) { mutableStateOf("") }
    val normalized = query.trim().removePrefix("@").lowercase()
    val valid = normalized.matches(Regex("[a-z0-9_]{3,32}")) && !normalized.startsWith("m_")
    Column(Modifier.fillMaxSize().padding(MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        TextButton(onClick = onBack) { Text("Back") }
        Text("Find people", style = MaterialTheme.typography.headlineSmall)
        OutlinedTextField(query, { query = it.take(33); searched = false; rows = emptyList(); error = "" },
            enabled = !busy, singleLine = true, modifier = Modifier.fillMaxWidth(),
            label = { Text("Username") }, placeholder = { Text("@username") })
        Text("Search by at least three username characters. Up to 30 matching accounts.",
            style = MaterialTheme.typography.bodySmall)
        Button(enabled = valid && !busy, onClick = {
            busy = true
            error = ""
            rows = emptyList()
            scope.launch {
                try {
                    val result = MobsterSession.authenticated("POST", "/community/accounts/search",
                        JSONObject().put("query", normalized), expectedId = owner)
                    if (MobsterSession.accountId.value == owner) {
                        val array = result.getJSONArray("items")
                        rows = List(array.length()) { array.getJSONObject(it) }
                        searched = true
                    }
                } catch (cancelled: CancellationException) { throw cancelled }
                catch (_: Exception) { error = "Search unavailable. Try again." }
                finally { busy = false }
            }
        }) { Text("Search") }
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
        if (searched && !busy && error.isBlank() && rows.isEmpty()) Text("No matching accounts.")
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(rows, key = { it.getString("accountId") }) { row ->
                OutlinedButton(onClick = { target = row.getString("accountId") },
                    modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.fillMaxWidth()) {
                        Text(row.optString("displayName"), style = MaterialTheme.typography.titleSmall)
                        Text("@" + row.optString("username"))
                    }
                }
            }
        }
    }
}
