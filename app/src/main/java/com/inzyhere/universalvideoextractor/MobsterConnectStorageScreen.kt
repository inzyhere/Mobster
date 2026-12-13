package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Cloud
import androidx.compose.material.icons.outlined.Shield
import androidx.compose.material3.*
import androidx.compose.runtime.*
import android.net.Uri
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.text.input.PasswordVisualTransformation

/** Provider picker. The parent must supply server-confirmed readiness and
 * launch provider-hosted consent. No local "connected" state or fake success.
 * Authorization does not indicate upload readiness.
 */
internal data class CreatorCloudOption(
    val id: String,
    val name: String,
    val includedStorage: String,
    val connectAvailable: Boolean,
    val connected: Boolean = false,
    val connecting: Boolean = false,
)

@Composable
internal fun MobsterConnectStorageScreen(
    options: List<CreatorCloudOption>,
    onConnect: (String) -> Unit,
    onBack: () -> Unit,
    message: String? = null,
) {
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState())
            .padding(horizontal = MobsterSpacing.md, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onBack) {
                Icon(Icons.AutoMirrored.Outlined.ArrowBack, contentDescription = "Back")
            }
            Text("Connect storage", style = MaterialTheme.typography.headlineSmall)
        }
        Text("Connect your cloud account to upload content on Mobster.",
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        options.forEachIndexed { index, option ->
            if (index > 0) HorizontalDivider()
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Icon(Icons.Outlined.Cloud, contentDescription = null,
                    modifier = Modifier.size(40.dp),
                    tint = MaterialTheme.colorScheme.primary)
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(option.name, style = MaterialTheme.typography.titleMedium)
                    Text(option.includedStorage, style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                OutlinedButton(
                    enabled = option.connectAvailable && !option.connected && !option.connecting,
                    onClick = { onConnect(option.id) },
                ) {
                    Text(when {
                        option.connected -> "Authorized"
                        option.connecting -> "Connecting…"
                        !option.connectAvailable -> "Unavailable"
                        else -> "Connect"
                    })
                }
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Icon(Icons.Outlined.Shield, contentDescription = null,
                tint = MaterialTheme.colorScheme.onSurfaceVariant)
            Text("Your files remain in your cloud account.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (!message.isNullOrBlank()) Text(message,
            style = MaterialTheme.typography.bodySmall)
    }
}

@Composable
internal fun MobsterCreatorStorageRoute(owner: String, onBack: () -> Unit) {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val scope = rememberCoroutineScope()
    var options by remember(owner) { mutableStateOf<List<CreatorCloudOption>>(emptyList()) }
    var message by remember(owner) { mutableStateOf<String?>(null) }
    var refresh by remember(owner) { mutableIntStateOf(0) }
    var opening by remember(owner) { mutableStateOf(false) }
    var b2Prefix by remember(owner) { mutableStateOf("") }
    var showB2 by remember(owner) { mutableStateOf(false) }
    DisposableEffect(lifecycle, owner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) refresh++
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    LaunchedEffect(owner, refresh) {
        try {
            val data = MobsterSession.authenticated("GET", "/me/storage/connections", expectedId = owner)
            val rows = data.getJSONArray("options")
            b2Prefix = data.optString("backblazePrefix")
            val connections = data.getJSONArray("connections")
            val authorizedConnections = (0 until connections.length()).map { connections.getJSONObject(it) }
                .filter { it.optString("state") == "authorized" }
            val authorized = authorizedConnections.map { it.optString("provider") }.toSet()
            val r2Connection = authorizedConnections.filter { it.optString("provider") == "cloudflare_r2" }.singleOrNull()
            if (MobsterSession.accountId.value == owner) {
                options = (0 until rows.length()).map { rows.getJSONObject(it) }.map {
                    CreatorCloudOption(it.getString("id"), it.getString("name"),
                        it.getString("description"), it.optBoolean("connectAvailable"),
                        connected = it.getString("id") in authorized)
                }
                message = when {
                    r2Connection != null -> {
                        val status = try {
                            MobsterSession.authenticated("POST", "/me/storage/cloudflare/preflight",
                                JSONObject().put("connectionId", r2Connection.getString("connectionId")),
                                expectedId = owner).optString("state")
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { "r2_unavailable" }
                        when (status) {
                            "reauthorization_required" -> {
                                options = options.map { if (it.id == "cloudflare_r2") it.copy(connected = false) else it }
                                "Authorization expired. Reconnect to continue."
                            }
                            "r2_access_required" -> "R2 access is not available for this account."
                            "spending_control_required", "bucket_ownership_unverified" ->
                                "Account authorized. Safe storage setup is not available yet."
                            else -> "Account authorized. R2 setup could not be verified."
                        }
                    }
                    authorized.isNotEmpty() -> "Account authorized. Storage setup is not ready yet."
                    options.none { it.connectAvailable } -> "Cloud storage setup is not available yet."
                    else -> null
                }
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) {
            options = emptyList()
            message = "Could not load cloud storage. Return and try again."
        }
    }
    MobsterConnectStorageScreen(
        options = options.map { it.copy(connecting = opening && it.id == "cloudflare_r2") },
        onBack = onBack, message = message,
        onConnect = { id ->
            if (!opening && id == "backblaze_b2" && b2Prefix.isNotBlank() && MobsterSession.accountId.value == owner) {
                showB2 = true
            } else if (!opening && id == "cloudflare_r2" && MobsterSession.accountId.value == owner) {
                opening = true
                scope.launch {
                    try {
                        val result = MobsterSession.authenticated("POST",
                            "/me/storage/cloudflare/connect", JSONObject(), expectedId = owner)
                        val url = Uri.parse(result.getString("authorizationUrl"))
                        check(url.scheme == "https" && url.host == "dash.cloudflare.com" &&
                            url.encodedAuthority == "dash.cloudflare.com" && url.path == "/oauth2/auth")
                        if (MobsterSession.accountId.value == owner) {
                            CustomTabsIntent.Builder().build().launchUrl(context, url)
                        }
                    } catch (cancelled: CancellationException) { throw cancelled }
                    catch (_: Exception) { message = "Could not open authorization. Try again." }
                    finally { opening = false }
                }
            }
        },
    )
    if (showB2) {
        // Non-saveable state: never put provider secrets in saved state or preferences.
        var keyId by remember { mutableStateOf("") }
        var key by remember { mutableStateOf("") }
        AlertDialog(onDismissRequest = { if (!opening) showB2 = false },
            title = { Text("Connect Backblaze") },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("For now Backblaze requires a one-time restricted application key. Do not use your master key.")
                    Text("Use a private bucket. Enable bucket listing and file read, write and delete permissions. Restrict the key to this file prefix:")
                    Text(b2Prefix, style = MaterialTheme.typography.bodySmall)
                    TextButton(onClick = {
                        CustomTabsIntent.Builder().build().launchUrl(context, Uri.parse("https://secure.backblaze.com/"))
                    }) { Text("Open Backblaze") }
                    OutlinedTextField(keyId, { keyId = it.take(128) }, label = { Text("Key ID") },
                        singleLine = true, enabled = !opening)
                    OutlinedTextField(key, { key = it.take(512) }, label = { Text("Application key") },
                        singleLine = true, enabled = !opening, visualTransformation = PasswordVisualTransformation())
                }
            },
            confirmButton = {
                TextButton(enabled = !opening && keyId.isNotBlank() && key.isNotBlank(), onClick = {
                    val body = JSONObject().put("keyId", keyId.trim()).put("applicationKey", key.trim())
                    key = ""; keyId = ""; opening = true
                    scope.launch {
                        try {
                            MobsterSession.authenticated("POST", "/me/storage/backblaze/connect", body, expectedId = owner)
                            showB2 = false
                            refresh++
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { message = "Could not verify Backblaze key. Check its restrictions and try again."; showB2 = false }
                        finally { opening = false }
                    }
                }) { Text("Connect") }
            }, dismissButton = { TextButton(enabled = !opening, onClick = { showB2 = false }) { Text("Cancel") } })
    }

}
