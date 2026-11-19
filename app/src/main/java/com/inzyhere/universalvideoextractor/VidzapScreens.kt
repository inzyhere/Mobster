package com.inzyhere.universalvideoextractor

import android.content.Intent
import android.content.ComponentName
import android.net.Uri
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.os.PowerManager
import android.provider.Settings
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.documentfile.provider.DocumentFile
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import org.json.JSONArray
import androidx.work.WorkManager
import androidx.work.WorkInfo
import androidx.work.Data
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.ExistingWorkPolicy
import java.io.File
import kotlinx.coroutines.delay
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun BrowserScreen(onAnalyzePage: (String) -> Unit) {
    val context = LocalContext.current
    var address by remember { mutableStateOf("https://www.google.com") }
    var currentPage by remember { mutableStateOf("https://www.google.com") }
    var detectedPage by remember { mutableStateOf("") }
    var showDetection by remember { mutableStateOf(false) }
    var webView by remember { mutableStateOf<WebView?>(null) }
    val shortcuts = listOf(
        "YouTube" to "https://m.youtube.com",
        "Instagram" to "https://www.instagram.com",
        "Facebook" to "https://m.facebook.com",
        "X" to "https://x.com",
        "Vimeo" to "https://vimeo.com",
        "Dailymotion" to "https://www.dailymotion.com"
    )

    Column(Modifier.fillMaxSize().padding(20.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
        Text("Browser", style = MaterialTheme.typography.headlineMedium)
        TextField(
            value = address,
            onValueChange = { address = it },
            modifier = Modifier.fillMaxWidth(),
            singleLine = true,
            placeholder = { Text("Search or enter website address") },
            shape = RoundedCornerShape(20.dp),
            colors = TextFieldDefaults.colors(
                focusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                unfocusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                focusedIndicatorColor = androidx.compose.ui.graphics.Color.Transparent,
                unfocusedIndicatorColor = androidx.compose.ui.graphics.Color.Transparent
            ),
            trailingIcon = {
                TextButton(onClick = {
                    val target = if (address.startsWith("http://") || address.startsWith("https://")) address
                    else "https://$address"
                    address = target
                    currentPage = target
                    webView?.loadUrl(target)
                }) { Text("Go") }
            }
        )
        FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            shortcuts.forEach { (name, url) ->
                Surface(
                    onClick = {
                        address = url
                        currentPage = url
                        webView?.loadUrl(url)
                    },
                    shape = RoundedCornerShape(50),
                    color = MaterialTheme.colorScheme.surfaceVariant
                ) {
                    Text(name, Modifier.padding(horizontal = 16.dp, vertical = 11.dp),
                        style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurface)
                }
            }
        }
        AndroidView(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            factory = { ctx ->
                WebView(ctx).apply {
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.mediaPlaybackRequiresUserGesture = true
                    webViewClient = object : WebViewClient() {
                        override fun onPageFinished(view: WebView, url: String) {
                            super.onPageFinished(view, url)
                            currentPage = url
                            address = url
                            val script = """
                                (function() {
                                  var found = [];
                                  document.querySelectorAll('video, video source, audio source').forEach(function(e) {
                                    var u = e.currentSrc || e.src || '';
                                    if (u && u.indexOf('blob:') !== 0) found.push(u);
                                  });
                                  performance.getEntriesByType('resource').forEach(function(e) {
                                    var u = e.name || '';
                                    if (/\.(mp4|m4v|webm|m3u8|mpd|mp3|m4a)(\?|$)/i.test(u)) found.push(u);
                                  });
                                  return JSON.stringify(Array.from(new Set(found)));
                                })();
                            """.trimIndent()
                            view.evaluateJavascript(script) { raw ->
                                try {
                                    val cleaned = org.json.JSONTokener(raw ?: "\"[]\"").nextValue() as? String ?: "[]"
                                    val items = JSONArray(cleaned)
                                    if (items.length() > 0 && context.getSharedPreferences("vidzap_settings", 0).getBoolean("auto_detect", true)) {
                                        detectedPage = items.optString(0, url)
                                        showDetection = true
                                    }
                                } catch (_: Exception) { }
                            }
                        }
                        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                            address = request.url.toString()
                            return false
                        }
                    }
                    webChromeClient = WebChromeClient()
                    loadUrl(currentPage)
                    webView = this
                }
            },
            update = { webView = it }
        )
        Text("Video detection works on media URLs exposed by the page. Some protected or dynamically streamed players may not expose a downloadable link.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    if (showDetection) {
        AlertDialog(
            onDismissRequest = { showDetection = false },
            title = { Text("Media detected") },
            text = { Text("Vidzap found a media URL. Analyze it with yt-dlp to check whether a supported download is available?") },
            confirmButton = {
                TextButton(onClick = {
                    showDetection = false
                    onAnalyzePage(detectedPage)
                }) { Text("Analyze media") }
            },
            dismissButton = { TextButton(onClick = { showDetection = false }) { Text("Not now") } }
        )
    }
}

@Composable
fun DownloadsScreen() {
    val context = LocalContext.current
    val workManager = remember { WorkManager.getInstance(context) }
    val jobs by produceState(initialValue = emptyList<WorkInfo>(), workManager) {
        while (true) {
            value = withContext(Dispatchers.IO) { workManager.getWorkInfosByTag(DownloadWorker.TAG).get() }
            delay(1500)
        }
    }
    var refresh by remember { mutableIntStateOf(0) }
    val items by produceState(initialValue = emptyList<Pair<Uri, String>>(), refresh) {
        value = withContext(Dispatchers.IO) {
            val found = mutableListOf<Pair<Uri, String>>()
            val projection = arrayOf(
                android.provider.MediaStore.MediaColumns._ID,
                android.provider.MediaStore.MediaColumns.DISPLAY_NAME,
                android.provider.MediaStore.MediaColumns.RELATIVE_PATH
            )
            try {
                context.contentResolver.query(
                    android.provider.MediaStore.Files.getContentUri("external"),
                    projection, null, null,
                    android.provider.MediaStore.MediaColumns.DATE_ADDED + " DESC"
                )?.use { cursor ->
                    val idCol = cursor.getColumnIndexOrThrow(android.provider.MediaStore.MediaColumns._ID)
                    val nameCol = cursor.getColumnIndexOrThrow(android.provider.MediaStore.MediaColumns.DISPLAY_NAME)
                    val pathCol = cursor.getColumnIndexOrThrow(android.provider.MediaStore.MediaColumns.RELATIVE_PATH)
                    while (cursor.moveToNext()) {
                        val path = cursor.getString(pathCol) ?: ""
                        if (path.contains("Vidzap", ignoreCase = true)) {
                            val uri = Uri.withAppendedPath(
                                android.provider.MediaStore.Files.getContentUri("external"),
                                cursor.getLong(idCol).toString()
                            )
                            found.add(uri to cursor.getString(nameCol))
                        }
                    }
                }
            } catch (_: Exception) { }
            val customTree = context.getSharedPreferences("vidzap_settings", 0)
                .getString("download_tree_uri", null)
            if (!customTree.isNullOrBlank()) {
                try {
                    DocumentFile.fromTreeUri(context, Uri.parse(customTree))?.listFiles()
                        ?.filter { it.isFile }
                        ?.forEach { file -> found.add(file.uri to (file.name ?: "Downloaded file")) }
                } catch (_: Exception) { }
            }
            found
        }
    }
    val activeCount = jobs.count {
        it.state == WorkInfo.State.RUNNING &&
            it.progress.getString("status") != "Waiting for a download slot"
    }
    val queuedCount = jobs.count {
        it.state == WorkInfo.State.ENQUEUED ||
            (it.state == WorkInfo.State.RUNNING && it.progress.getString("status") == "Waiting for a download slot")
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(24.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
        Text("Downloads", style = MaterialTheme.typography.headlineMedium)
        Text("$activeCount active · $queuedCount queued · up to 3 simultaneous downloads",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text("Transfers wait for a network connection and keep resumable partial files when the source supports HTTP range requests.")
        if (jobs.isEmpty()) Text("No background downloads yet.")
        jobs.sortedByDescending { it.runAttemptCount }.forEach { work ->
            val jobData = if (work.progress.getString(DownloadWorker.KEY_URL) != null) work.progress else work.outputData
            val name = jobData.getString(DownloadWorker.KEY_TITLE) ?: "Vidzap download"
            val paused = work.state == WorkInfo.State.SUCCEEDED && work.outputData.getString("status") == "paused"
            val percent = if (paused) work.outputData.getInt("percent", 0) else work.progress.getInt("percent", 0)
            val failed = work.state == WorkInfo.State.FAILED
            val running = work.state == WorkInfo.State.RUNNING || work.state == WorkInfo.State.ENQUEUED
            val status = when {
                paused -> "Paused"
                work.outputData.getString("status") == "cancelled" -> "Cancelled"
                failed -> work.outputData.getString("error") ?: "Failed"
                work.state == WorkInfo.State.SUCCEEDED -> "Completed"
                work.state == WorkInfo.State.CANCELLED -> "Cancelled"
                else -> work.progress.getString("status") ?: work.state.toString().lowercase()
            }
            Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(22.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
                Column(Modifier.fillMaxWidth().padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text(name, style = MaterialTheme.typography.titleMedium)
                    Text(status, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    if (running || paused) LinearProgressIndicator(progress = { if (paused) percent / 100f else percent.coerceIn(0, 100) / 100f }, modifier = Modifier.fillMaxWidth())
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (running && work.state == WorkInfo.State.RUNNING) TextButton(onClick = {
                            val dir = jobData.getString(DownloadWorker.KEY_JOB_DIR)
                            if (dir != null) File(dir, "control").writeText("pause")
                        }) { Text("Pause") }
                        if (running) TextButton(onClick = {
                            val dir = jobData.getString(DownloadWorker.KEY_JOB_DIR)
                            if (work.state == WorkInfo.State.RUNNING && dir != null) {
                                File(dir, "control").writeText("cancel")
                            } else {
                                workManager.cancelWorkById(work.id)
                            }
                        }) { Text("Cancel") }
                        if (paused || failed || work.state == WorkInfo.State.CANCELLED || work.outputData.getString("status") == "cancelled") Button(onClick = {
                            val dir = jobData.getString(DownloadWorker.KEY_JOB_DIR) ?: return@Button
                            val request = OneTimeWorkRequestBuilder<DownloadWorker>()
                                .setConstraints(DownloadWorker.networkConstraints())
                                .setInputData(Data.Builder().putString(DownloadWorker.KEY_URL, jobData.getString(DownloadWorker.KEY_URL))
                                    .putString(DownloadWorker.KEY_FORMAT, jobData.getString(DownloadWorker.KEY_FORMAT))
                                    .putString(DownloadWorker.KEY_TITLE, name).putString(DownloadWorker.KEY_JOB_DIR, dir).build())
                                .addTag(DownloadWorker.TAG).build()
                            workManager.enqueueUniqueWork("vidzap-download-${File(dir).name}", ExistingWorkPolicy.REPLACE, request)
                        }) { Text(if (paused) "Resume" else "Retry") }
                    }
                }
            }
        }
        Text("Saved files", style = MaterialTheme.typography.titleLarge)
        TextButton(onClick = { refresh++ }) { Text("Refresh", color = MaterialTheme.colorScheme.primary) }
        if (items.isEmpty()) Text("No Vidzap downloads found yet.")
        items.forEach { (uri, name) ->
            Surface(
                onClick = {
                    val intent = Intent(Intent.ACTION_VIEW).apply {
                        setDataAndType(uri, context.contentResolver.getType(uri) ?: "*/*")
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                    try { context.startActivity(intent) } catch (_: Exception) { }
                },
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(18.dp),
                color = MaterialTheme.colorScheme.surfaceVariant
            ) {
                Row(Modifier.padding(horizontal = 16.dp, vertical = 15.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Text(name, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                    Text("Open", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
                }
            }
        }
    }
}


private fun isMediaAccessibilityEnabled(context: android.content.Context): Boolean {
    val expected = ComponentName(context, MediaAccessibilityService::class.java).flattenToString()
    val enabled = Settings.Secure.getString(
        context.contentResolver,
        Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES
    ).orEmpty()
    return enabled.split(':').any { it.equals(expected, ignoreCase = true) }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(darkMode: Boolean, onThemeChange: (Boolean) -> Unit) {
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("vidzap_settings", 0) }
    var quality by remember { mutableStateOf(prefs.getString("default_quality", "Best available") ?: "Best available") }
    var location by remember { mutableStateOf(prefs.getString("download_location", "Downloads/Vidzap") ?: "Downloads/Vidzap") }
    var autoDetect by remember { mutableStateOf(prefs.getBoolean("auto_detect", true)) }
    var qualityOpen by remember { mutableStateOf(false) }
    val customTree = remember { prefs.getString("download_tree_uri", null) }
    var customFolderName by remember { mutableStateOf(customTree?.let {
        DocumentFile.fromTreeUri(context, Uri.parse(it))?.name
    } ?: "") }
    val folderPicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri != null) {
            try {
                context.contentResolver.takePersistableUriPermission(uri,
                    Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
                prefs.edit().putString("download_tree_uri", uri.toString()).apply()
                customFolderName = DocumentFile.fromTreeUri(context, uri)?.name ?: "Selected folder"
                location = "Custom folder"
            } catch (_: Exception) { }
        }
    }
    val qualities = listOf("Best available", "1080p", "720p", "480p", "360p", "Audio only")
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(24.dp), verticalArrangement = Arrangement.spacedBy(22.dp)) {
        Text("Settings", style = MaterialTheme.typography.headlineMedium)
        Text("Downloads", style = MaterialTheme.typography.titleMedium)
        ExposedDropdownMenuBox(expanded = qualityOpen, onExpandedChange = { qualityOpen = !qualityOpen }) {
            TextField(value = quality, onValueChange = {}, readOnly = true, label = { Text("Default quality") },
                modifier = Modifier.fillMaxWidth().menuAnchor(), shape = RoundedCornerShape(18.dp),
                colors = TextFieldDefaults.colors(
                    focusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                    unfocusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                    focusedIndicatorColor = androidx.compose.ui.graphics.Color.Transparent,
                    unfocusedIndicatorColor = androidx.compose.ui.graphics.Color.Transparent
                ))
            ExposedDropdownMenu(expanded = qualityOpen, onDismissRequest = { qualityOpen = false }) {
                qualities.forEach { item -> DropdownMenuItem(text = { Text(item) }, onClick = {
                    quality = item; prefs.edit().putString("default_quality", item).apply(); qualityOpen = false
                }) }
            }
        }
        Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(22.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
            Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Download folder", style = MaterialTheme.typography.titleMedium)
                Text(if (customFolderName.isNotBlank()) "Custom: $customFolderName" else "Default: ${location}",
                    style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Button(onClick = { folderPicker.launch(null) }, modifier = Modifier.fillMaxWidth()) {
                    Text("Choose custom folder")
                }
                if (customFolderName.isNotBlank()) {
                    TextButton(onClick = {
                        prefs.edit().remove("download_tree_uri").apply()
                        customFolderName = ""
                        location = "Downloads/Vidzap"
                        prefs.edit().putString("download_location", location).apply()
                    }) { Text("Use default Downloads folder") }
                } else {
                    Text("Choose any folder available to Android. Vidzap will save completed downloads there.",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        Text("Automatic detection", style = MaterialTheme.typography.titleMedium)
        var accessibilityEnabled by remember {
            mutableStateOf(isMediaAccessibilityEnabled(context))
        }
        val accessibilitySettingsLauncher = rememberLauncherForActivityResult(
            ActivityResultContracts.StartActivityForResult()
        ) {
            accessibilityEnabled = isMediaAccessibilityEnabled(context)
        }
        Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(22.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
            Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
                Text(
                    if (accessibilityEnabled) "Accessibility detection is enabled" else "Accessibility detection needs setup",
                    style = MaterialTheme.typography.bodyLarge
                )
                Text(
                    "Required for automatic detection in other apps. Vidzap checks visible links and text exposed by Android Accessibility. It does not record screenshots or inspect encrypted network traffic. Candidate links are analysed on this device.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Button(
                    onClick = {
                        accessibilitySettingsLauncher.launch(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
                    },
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(if (accessibilityEnabled) "Review accessibility settings" else "Enable Vidzap accessibility")
                }
                if (!accessibilityEnabled) {
                    Text(
                        "1. Find Vidzap media detection under Downloaded apps / Installed services and switch it on. 2. If Android shows “App was denied access” or “Restricted setting”, leave Settings, open Android Settings > Apps > Vidzap > tap the ⋮ menu > Allow restricted settings, and confirm. 3. Return to Accessibility and enable Vidzap. This extra confirmation is Android's protection for APKs installed outside a recognised app store; Vidzap cannot grant it for you.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
        }
        Text("Background activity", style = MaterialTheme.typography.titleMedium)
        val powerManager = remember { context.getSystemService(android.content.Context.POWER_SERVICE) as PowerManager }
        val batteryUnrestricted = remember {
            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M)
                powerManager.isIgnoringBatteryOptimizations(context.packageName)
            else true
        }
        Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(22.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
            Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(if (batteryUnrestricted) "Battery optimisation is not restricting Vidzap" else "Battery optimisation may limit background work",
                    style = MaterialTheme.typography.bodyLarge)
                Text("Open Android's battery settings to allow unrestricted background activity. This can improve long downloads, but may use more battery. Android and your device manufacturer still control background limits.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Button(onClick = {
                    try {
                        context.startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                    } catch (_: Exception) {
                        context.startActivity(Intent(Settings.ACTION_SETTINGS))
                    }
                }, modifier = Modifier.fillMaxWidth()) {
                    Text("Manage battery optimisation")
                }
            }
        }
        Text("Appearance", style = MaterialTheme.typography.titleMedium)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Dark appearance", style = MaterialTheme.typography.bodyLarge)
                Text("Use the warm midnight palette.", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Switch(checked = darkMode, onCheckedChange = onThemeChange)
        }
        Text("Browser", style = MaterialTheme.typography.titleMedium)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Automatic video detection", style = MaterialTheme.typography.bodyLarge)
                Text("Allow Vidzap to analyse supported media candidates and show the floating download button only when formats are found.", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Switch(checked = autoDetect, onCheckedChange = {
                autoDetect = it; prefs.edit().putBoolean("auto_detect", it).apply()
            })
        }
        Text("Vidzap downloads only media you own or are authorized to save. Website support depends on yt-dlp and the source site.", style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
fun AboutScreen() {
    val context = LocalContext.current
    fun open(url: String) {
        try { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) } catch (_: Exception) { }
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(24.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
        Text("About", style = MaterialTheme.typography.headlineMedium)
        Text("Vidzap", style = MaterialTheme.typography.headlineLarge, color = MaterialTheme.colorScheme.primary)
        Text("A lightweight video downloader built with Android, Kotlin, Jetpack Compose and yt-dlp.")
        Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(22.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
            Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
                Text("Developer", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
                Text("inzyhere", style = MaterialTheme.typography.titleLarge)
                Text("Independent developer · Creator of Vidzap")
            }
        }
        TextButton(onClick = { open("https://github.com/inzyhere") }, modifier = Modifier.fillMaxWidth()) { Text("GitHub profile · @inzyhere") }
        Button(onClick = { open("https://github.com/inzyhere/UniversalVideoExtractor") }, modifier = Modifier.fillMaxWidth()) { Text("Vidzap source repository") }
        Text("Version 0.5.1 · FFmpeg stream merging", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
