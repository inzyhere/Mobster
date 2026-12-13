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
            if (!opening && id == "cloudflare_r2" && MobsterSession.accountId.value == owner) {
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
}
