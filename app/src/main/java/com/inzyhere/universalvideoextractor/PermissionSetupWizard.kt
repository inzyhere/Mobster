package com.inzyhere.universalvideoextractor

import android.Manifest
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner

private data class SetupPermissionStatus(
    val notifications: Boolean,
    val accessibility: Boolean,
    val autoDetection: Boolean,
    val mediaSession: Boolean,
    val battery: Boolean
)

@Composable
internal fun PermissionSetupWizard(onFinish: () -> Unit) {
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    val prefs = remember { context.getSharedPreferences("vidzap_settings", Context.MODE_PRIVATE) }
    var refreshKey by remember { mutableStateOf(0) }
    var showDisclosure by remember { mutableStateOf(false) }
    val notificationLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) DownloadRecommendationWorker.scheduleCheck(context)
        refreshKey++
    }

    fun status(): SetupPermissionStatus {
        val accessibility = MobsterPermissionPolicy.hasAccessibility(context)
        return SetupPermissionStatus(
            notifications = MobsterPermissionPolicy.hasNotifications(context),
            accessibility = accessibility,
            autoDetection = MobsterPermissionPolicy.automaticDetectionEnabled(accessibility,
                prefs.getBoolean("accessibility_disclosure_accepted", false), prefs.getBoolean("auto_detect", false)),
            mediaSession = MobsterPermissionPolicy.hasMediaSessionAccess(context),
            battery = Build.VERSION.SDK_INT < Build.VERSION_CODES.M ||
                (context.getSystemService(Context.POWER_SERVICE) as PowerManager)
                    .isIgnoringBatteryOptimizations(context.packageName)
        )
    }

    var current by remember { mutableStateOf(status()) }
    val accessibilityLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) {
        current = status()
        prefs.edit().putBoolean("auto_detect", MobsterPermissionPolicy.allowAfterSettings(
            current.accessibility, prefs.getBoolean("accessibility_disclosure_accepted", false), true
        )).apply()
        current = status()
    }
    fun requestAccessibility() {
        if (current.accessibility) {
            prefs.edit().putBoolean("auto_detect", prefs.getBoolean("accessibility_disclosure_accepted", false)).apply()
            current = status()
        } else {
            prefs.edit().putBoolean("auto_detect", false).apply()
            MobsterPermissionPolicy.openSettings(context, Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) {
                accessibilityLauncher.launch(it)
            }
        }
    }
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                current = status()
                if (!current.accessibility) prefs.edit().putBoolean("auto_detect", false).apply()
                refreshKey++
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }
    // Re-read after an in-app runtime permission result.
    androidx.compose.runtime.LaunchedEffect(refreshKey) { current = status() }

    fun openSettings(action: String) {
        MobsterPermissionPolicy.openSettings(context, Intent(action))
    }

    AlertDialog(
        onDismissRequest = onFinish,
        title = {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Set up Mobster")
                Text(
                    "Choose optional Android features. No special access is required for normal Mobster use.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
        },
        text = {
            Column(
                Modifier.fillMaxWidth().heightIn(max = 470.dp).verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                SetupPermissionRow(
                    title = "Notifications",
                    detail = "Show download progress, completion alerts and smart offline-download suggestions.",
                    enabled = current.notifications,
                    actionLabel = if (current.notifications) "Manage" else "Allow",
                    onClick = {
                        if (MobsterPermissionPolicy.notificationRequiresRuntimePrompt(context)) {
                            MobsterPermissionPolicy.recordNotificationPrompt(context)
                            notificationLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                        } else {
                            MobsterPermissionPolicy.openSettings(context, MobsterPermissionPolicy.notificationSettings(context))
                        }
                    }
                )
                SetupPermissionRow(
                    title = "Automatic link detection (optional)",
                    detail = "Detect supported links exposed by another app through Android Accessibility. " +
                        MobsterPermissionPolicy.restrictedAccessNote(Build.VERSION.SDK_INT),
                    enabled = current.autoDetection,
                    actionLabel = if (current.autoDetection) "Manage" else "Review",
                    onClick = {
                        if (current.autoDetection) openSettings(Settings.ACTION_ACCESSIBILITY_SETTINGS)
                        else if (prefs.getBoolean("accessibility_disclosure_accepted", false)) requestAccessibility()
                        else showDisclosure = true
                    }
                )
                SetupPermissionRow(
                    title = "Notification access · Media sessions",
                    detail = "Optional access to media-session metadata voluntarily published by other apps. Android may also restrict it for downloaded apps.",
                    enabled = current.mediaSession,
                    actionLabel = if (current.mediaSession) "Enabled" else "Review",
                    onClick = { MobsterPermissionPolicy.openMediaSessionSettings(context) }
                )
                SetupPermissionRow(
                    title = "Battery optimisation",
                    detail = "Allow Mobster more freedom to continue background work. Android may still limit background execution.",
                    enabled = current.battery,
                    actionLabel = if (current.battery) "Unrestricted" else "Manage",
                    onClick = { openSettings(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS) }
                )
                Text(
                    MobsterPermissionPolicy.SHARE_FALLBACK + " You can skip all optional setup.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
        },
        confirmButton = {
            Button(onClick = onFinish) { Text("Continue to Mobster") }
        },
        dismissButton = {
            OutlinedButton(onClick = onFinish) { Text("Skip for now") }
        },
        shape = RoundedCornerShape(MobsterCorners.sheet)
    )

    if (showDisclosure) {
        AlertDialog(
            onDismissRequest = { showDisclosure = false },
            title = { Text("Allow media detection in other apps?") },
            text = {
                Text(
                    "To detect supported media while you use another app, Mobster reads text, content descriptions and URLs exposed by that app through Android Accessibility. This information is processed locally and is not uploaded to Mobster servers. Detection is optional and not guaranteed. " +
                    MobsterPermissionPolicy.restrictedAccessNote(Build.VERSION.SDK_INT) + " " +
                    MobsterPermissionPolicy.SHARE_FALLBACK
                )
            },
            confirmButton = {
                Button(onClick = {
                    prefs.edit()
                        .putBoolean("accessibility_disclosure_accepted", true)
                        .apply()
                    showDisclosure = false
                    requestAccessibility()
                }) { Text("I understand · Continue") }
            },
            dismissButton = {
                OutlinedButton(onClick = { showDisclosure = false }) { Text("Cancel") }
            }
        )
    }
}

@Composable
private fun SetupPermissionRow(
    title: String,
    detail: String,
    enabled: Boolean,
    actionLabel: String,
    onClick: () -> Unit
) {
    Card(
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
        shape = RoundedCornerShape(MobsterCorners.card)
    ) {
        Row(
            Modifier.fillMaxWidth().padding(13.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                Text(title, style = MaterialTheme.typography.titleSmall)
                Text(detail, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text(
                    if (enabled) "Enabled" else "Not enabled · optional",
                    style = MaterialTheme.typography.labelSmall,
                    color = if (enabled) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
            OutlinedButton(onClick = onClick) { Text(actionLabel) }
        }
    }
}
