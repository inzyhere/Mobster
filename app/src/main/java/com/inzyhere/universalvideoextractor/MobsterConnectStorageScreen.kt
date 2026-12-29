package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ChevronRight
import androidx.compose.material.icons.outlined.Cloud
import androidx.compose.material.icons.outlined.Shield
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import android.net.Uri
import android.graphics.BitmapFactory
import android.util.Base64
import android.text.format.Formatter
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.ui.graphics.asImageBitmap
import kotlinx.coroutines.delay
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

internal fun creatorB2ErrorMessage(code: String?): String = when (code) {
    "b2_invalid_key_format" -> "Check the application key ID and key format."
    "b2_key_rejected" -> "Backblaze rejected this key. Check the key ID, secret and expiry."
    "b2_bucket_scope" -> "Choose exactly one private bucket. Do not use an all-buckets or master key."
    "b2_prefix_scope" -> "Enter the exact Mobster file name prefix shown above when creating your key."
    "b2_key_permissions" -> "Choose Read Only with bucket and file listing; do not grant administration permissions."
    "b2_bucket_listing" -> "Enable Allow List All Bucket Names on the restricted key."
    "b2_private_bucket" -> "The selected bucket must be private and match the key."
    "b2_provider_response", "b2_provider_unavailable" -> "Backblaze verification is temporarily unavailable. Try again."
    else -> "Could not verify this key. Check the bucket, prefix and permissions."
}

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
    val disconnectAvailable: Boolean = false,
)

@Composable
internal fun MobsterConnectStorageScreen(
    owner: String,
    options: List<CreatorCloudOption>,
    onConnect: (String) -> Unit,
    onBack: () -> Unit,
    message: String? = null,
) {
    Column(Modifier.fillMaxSize()) {
        CreationHeader("Connect storage", onBack)
        Column(Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState())
            .padding(horizontal = MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            CreationCreatorIdentity(owner)
            HorizontalDivider(color = MaterialTheme.colorScheme.outline.copy(alpha = .35f))
            if (options.isEmpty() && message == null) LinearProgressIndicator(Modifier.fillMaxWidth())
            options.forEach { option ->
                val enabled = !option.connecting && if (option.connected) {
                    option.disconnectAvailable
                } else option.connectAvailable
                Row(Modifier.fillMaxWidth().heightIn(min = 64.dp)
                    .then(if (enabled && !option.connected) Modifier.clickable { onConnect(option.id) } else Modifier),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Icon(Icons.Outlined.Cloud, null, Modifier.size(24.dp))
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(option.name, style = MaterialTheme.typography.titleMedium)
                        Text(option.includedStorage, style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    when {
                        option.connecting -> CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                        option.connected && option.disconnectAvailable -> TextButton(enabled = enabled, onClick = { onConnect(option.id) }) { Text("Disconnect") }
                        option.connected -> Text("Authorized", style = MaterialTheme.typography.bodySmall)
                        !option.connectAvailable -> Text("Unavailable", style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                        else -> Icon(Icons.Outlined.ChevronRight, "Connect", Modifier.size(22.dp))
                    }
                }
            }
            Row(Modifier.padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Icon(Icons.Outlined.Shield, null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
                Text("Your files remain in your cloud account.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (!message.isNullOrBlank()) Text(message,
                style = MaterialTheme.typography.bodySmall)
        }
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
    var activeProvider by remember(owner) { mutableStateOf<String?>(null) }
    var opening by remember(owner) { mutableStateOf(false) }
    var device by remember(owner) { mutableStateOf<JSONObject?>(null) }
    var teraId by remember(owner) { mutableStateOf<String?>(null) }
    var disconnect by remember(owner) { mutableStateOf<Pair<String, String>?>(null) }
    var connectionIds by remember(owner) { mutableStateOf<Map<String, String>>(emptyMap()) }
    suspend fun terabox(action: String, data: JSONObject) =
        MobsterSession.authenticated("POST", "/me/storage/terabox/$action", data, expectedId = owner)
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
                connectionIds = authorizedConnections.groupBy { it.getString("provider") }
                    .mapValues { (_, entries) -> entries.first().getString("connectionId") }
                options = (0 until rows.length()).map { rows.getJSONObject(it) }.map {
                    CreatorCloudOption(it.getString("id"), it.getString("name"),
                        it.getString("description"), it.optBoolean("connectAvailable"),
                        connected = it.getString("id") in authorized,
                        disconnectAvailable = it.optBoolean("disconnectAvailable", it.optBoolean("connectAvailable")))
                }
                val connection = authorizedConnections.singleOrNull { it.optString("provider") == "terabox" }
                teraId = connection?.getString("connectionId")
                message = when {
                    connection != null && options.none { it.id == "terabox" && it.connectAvailable } ->
                        "TeraBox is currently unavailable. You can still disconnect."
                    connection != null -> {
                        try {
                            val status = terabox("preflight", JSONObject().put("connectionId", teraId))
                            val available = Formatter.formatFileSize(context, status.getLong("availableBytes"))
                            if (status.optBoolean("publicUploadAvailable")) {
                                val limit = Formatter.formatFileSize(context, status.getLong("effectiveUploadLimitBytes"))
                                "$available free on TeraBox. Upload up to $limit per file."
                            } else "$available free on TeraBox. Public uploads are unavailable."
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { "Could not check TeraBox. Try again or disconnect and reconnect." }
                    }
                    r2Connection != null -> {
                        val status = try {
                            MobsterSession.authenticated("POST", "/me/storage/cloudflare/preflight",
                                JSONObject().put("connectionId", r2Connection.getString("connectionId")),
                                expectedId = owner).optString("state")
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { "r2_unavailable" }
                        when (status) {
                            "reauthorization_required" -> {
                                connectionIds = connectionIds - "cloudflare_r2"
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
        owner = owner,
        options = options.map { it.copy(
            connectAvailable = it.connectAvailable && !opening && device == null,
            disconnectAvailable = it.disconnectAvailable && !opening && device == null,
            connecting = (opening || device != null) && it.id == activeProvider,
        ) },
        onBack = onBack, message = message,
        onConnect = { id ->
            activeProvider = id
            if (!opening && MobsterSession.accountId.value == owner && connectionIds[id] != null) {
                disconnect = id to connectionIds.getValue(id)
            } else if (!opening && id == "terabox" && MobsterSession.accountId.value == owner) {
                    opening = true
                    scope.launch {
                        try {
                            device = terabox("connect", JSONObject())
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { message = "Could not connect to TeraBox. Try again." }
                        finally { opening = false }
                    }
            } else if (!opening && id == "backblaze_b2" && b2Prefix.isNotBlank() && MobsterSession.accountId.value == owner) {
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
    device?.let { attempt ->
        val payload = remember(attempt) { JSONObject().put("attemptId", attempt.getString("attemptId")) }
        val image = remember(attempt) {
            runCatching {
                val bytes = Base64.decode(attempt.getString("qrPng"), Base64.DEFAULT)
                BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
            }.getOrNull()
        }
        fun cancel() {
            device = null
            scope.launch {
                try { terabox("cancel", payload) }
                catch (cancelled: CancellationException) { throw cancelled }
                catch (_: Exception) { message = "Check your connection status before trying again." }
                refresh++
            }
        }
        LaunchedEffect(attempt) {
            try {
                check(image != null)
                val interval = attempt.getLong("intervalSeconds").coerceIn(3, 60)
                val deadline = android.os.SystemClock.elapsedRealtime() +
                    attempt.getLong("expiresInSeconds").coerceIn(1, 600) * 1000L
                while (android.os.SystemClock.elapsedRealtime() < deadline) {
                    delay(interval * 1000L)
                    val status = terabox("poll", payload).getString("state")
                    if (status == "authorized") {
                        refresh++
                        return@LaunchedEffect
                    }
                    if (status != "pending") break
                }
                message = "TeraBox code expired. Connect again for a new code."
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { message = "TeraBox connection failed. Try again." }
            finally { device = null }
        }
        androidx.compose.ui.window.Dialog(onDismissRequest = { cancel() },
            properties = androidx.compose.ui.window.DialogProperties(
                usePlatformDefaultWidth = false,
                securePolicy = androidx.compose.ui.window.SecureFlagPolicy.SecureOn)) {
            Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
                    CreationHeader("Connect TeraBox", { cancel() })
                    Column(Modifier.fillMaxWidth().padding(MobsterSpacing.md),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(20.dp)) {
                        Text("Scan with the TeraBox app on another device and approve access. Keep this code private.",
                            modifier = Modifier.fillMaxWidth())
                        if (image != null) {
                            Spacer(Modifier.height(24.dp))
                            Surface(Modifier.size(184.dp), shape = androidx.compose.foundation.shape.RoundedCornerShape(12.dp),
                                color = MobsterPalette.White) {
                                Image(image, "TeraBox authorization code", Modifier.fillMaxSize().padding(14.dp))
                            }
                            Text("Waiting for approval…", style = MaterialTheme.typography.bodyMedium)
                        } else Text("Could not display the authorization code.")
                        FilledTonalButton(onClick = { cancel() }) { Text("Cancel") }
                    }
                }
            }
        }
    }
    disconnect?.let { (provider, cid) ->
        val name = options.firstOrNull { it.id == provider }?.name ?: provider
        val route = when (provider) {
            "backblaze_b2" -> "backblaze"
            "cloudflare_r2" -> "cloudflare"
            else -> "terabox"
        }
        AlertDialog(onDismissRequest = { disconnect = null }, title = { Text("Disconnect $name?") },
            text = { Text("This removes Mobster's stored access. Your files stay in $name. Revoke the grant or key in $name too. Mobster uploads using this connection will stop playing.") },
            confirmButton = {
                TextButton(onClick = {
                    disconnect = null
                    opening = true
                    scope.launch {
                        try {
                            MobsterSession.authenticated("POST", "/me/storage/$route/disconnect",
                                JSONObject().put("connectionId", cid), expectedId = owner)
                            refresh++
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { message = "Could not disconnect. Try again." }
                        finally { opening = false }
                    }
                }) { Text("Disconnect") }
            },
            dismissButton = { TextButton(onClick = { disconnect = null }) { Text("Cancel") } })
    }
    if (showB2) {
        // Non-saveable state: never put provider secrets in saved state or preferences.
        var keyId by remember { mutableStateOf("") }
        var key by remember { mutableStateOf("") }
        var b2Error by remember { mutableStateOf("") }
        androidx.compose.ui.window.Dialog(onDismissRequest = { if (!opening) showB2 = false },
            properties = androidx.compose.ui.window.DialogProperties(
                usePlatformDefaultWidth = false,
                securePolicy = androidx.compose.ui.window.SecureFlagPolicy.SecureOn)) {
            Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
                    CreationHeader("Connect Backblaze", { showB2 = false }, enabled = !opening)
                    Column(Modifier.fillMaxWidth().padding(MobsterSpacing.md),
                        verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        Text("Use a restricted application key. Do not use your master key.")
                        Text("For the connection test, choose one private bucket, Read Only, and Allow List All Bucket Names. No files will be uploaded. Set this exact file name prefix:")
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(b2Prefix, style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
                            TextButton(onClick = {
                                context.getSystemService(android.content.ClipboardManager::class.java)
                                    ?.setPrimaryClip(android.content.ClipData.newPlainText("Mobster folder prefix", b2Prefix))
                            }) { Text("Copy prefix") }
                        }
                        TextButton(onClick = {
                            CustomTabsIntent.Builder().build().launchUrl(context, Uri.parse("https://secure.backblaze.com/"))
                        }) { Text("Open Backblaze") }
                        OutlinedTextField(keyId, { keyId = it.take(128); b2Error = "" }, label = { Text("Key ID") },
                            singleLine = true, enabled = !opening, modifier = Modifier.fillMaxWidth())
                        OutlinedTextField(key, { key = it.take(512); b2Error = "" }, label = { Text("Application key") },
                            singleLine = true, enabled = !opening, visualTransformation = PasswordVisualTransformation(),
                            modifier = Modifier.fillMaxWidth())
                        if (b2Error.isNotBlank()) Text(b2Error, color = MaterialTheme.colorScheme.error,
                            style = MaterialTheme.typography.bodyMedium)
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Button(enabled = !opening && keyId.isNotBlank() && key.isNotBlank(), onClick = {
                                val body = JSONObject().put("keyId", keyId.trim()).put("applicationKey", key.trim())
                                b2Error = ""; opening = true
                                scope.launch {
                                    try {
                                        MobsterSession.authenticated("POST", "/me/storage/backblaze/connect", body, expectedId = owner)
                                        key = ""; keyId = ""; showB2 = false
                                        refresh++
                                    } catch (cancelled: CancellationException) { throw cancelled }
                                    catch (error: AccountError) { b2Error = creatorB2ErrorMessage(error.code); key = "" }
                                    catch (_: Exception) { b2Error = creatorB2ErrorMessage(null); key = "" }
                                    finally { opening = false }
                                }
                            }) { Text("Connect") }
                            TextButton(enabled = !opening, onClick = { showB2 = false }) { Text("Cancel") }
                        }
                        if (opening) LinearProgressIndicator(Modifier.fillMaxWidth())
                    }
                }
            }
        }
    }

}
