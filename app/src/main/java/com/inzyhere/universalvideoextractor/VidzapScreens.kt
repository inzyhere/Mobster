package com.inzyhere.universalvideoextractor

import android.content.Context
import android.widget.Toast
import android.content.Intent
import android.content.ComponentName
import android.net.Uri
import android.os.PowerManager
import android.provider.Settings
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.documentfile.provider.DocumentFile
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.foundation.background
import coil.compose.AsyncImage
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material.icons.outlined.Info
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.work.WorkManager
import androidx.work.WorkInfo
import androidx.work.Data
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.ExistingWorkPolicy
import java.io.File
import kotlinx.coroutines.delay
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.launch
import com.chaquo.python.Python
import org.json.JSONObject

@Composable
fun DownloadsScreen() {
    val context = LocalContext.current
    val workManager = remember { WorkManager.getInstance(context) }
    val torrentDownloads by MobsterTorrentEngine.downloads.collectAsState()
    val hasSavedTorrentTasks by MobsterTorrentEngine.hasSavedTasks.collectAsState()
    var showAddTorrent by remember { mutableStateOf(false) }
    var magnetDraft by remember { mutableStateOf("") }
    var sequentialTorrent by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val torrentFilePicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            scope.launch {
                runCatching {
                    withContext(Dispatchers.IO) {
                        MobsterTorrentEngine.addTorrentFile(context, uri, sequentialTorrent)
                    }
                }.onSuccess {
                    sequentialTorrent = false
                    showAddTorrent = false
                    Toast.makeText(context, "Torrent added", Toast.LENGTH_SHORT).show()
                }.onFailure {
                    Toast.makeText(context, it.message ?: "Could not add torrent file", Toast.LENGTH_LONG).show()
                }
            }
        }
    }
    LaunchedEffect(Unit) { MobsterTorrentEngine.restoreServiceIfNeeded(context) }
    val jobs by produceState(initialValue = emptyList<WorkInfo>(), workManager) {
        while (true) {
            value = withContext(Dispatchers.IO) { workManager.getWorkInfosByTag(DownloadWorker.TAG).get() }
            delay(1500)
        }
    }
    var refresh by remember { mutableIntStateOf(0) }
    var hiddenIds by remember {
        mutableStateOf(
            context.getSharedPreferences("mobster_download_history", Context.MODE_PRIVATE)
                .getStringSet("hidden_work_ids", emptySet()).orEmpty().toSet()
        )
    }
    val visibleJobs = jobs.filterNot { hiddenIds.contains(it.id.toString()) }
    var knownDownloadStates by remember { mutableStateOf<Map<String, WorkInfo.State>>(emptyMap()) }
    var downloadStatesInitialized by remember { mutableStateOf(false) }
    LaunchedEffect(jobs) {
        if (!downloadStatesInitialized) {
            knownDownloadStates = jobs.associate { it.id.toString() to it.state }
            downloadStatesInitialized = true
        } else {
            jobs.forEach { work ->
                val key = work.id.toString()
                val previous = knownDownloadStates[key]
                if (previous != null && previous != work.state) {
                    val result = work.outputData.getString("status").orEmpty()
                    val title = DownloadTaskManager.dataFor(work, context)
                        .getString(DownloadWorker.KEY_TITLE).orEmpty()
                    when {
                        work.state == WorkInfo.State.SUCCEEDED && result == "completed" ->
                            Toast.makeText(context, "Download complete · ${title.ifBlank { "Your video is ready" }}", Toast.LENGTH_SHORT).show()
                        work.state == WorkInfo.State.FAILED ->
                            Toast.makeText(context, "Download failed · ${title.ifBlank { "Check the download details" }}", Toast.LENGTH_LONG).show()
                        work.state == WorkInfo.State.CANCELLED ->
                            Toast.makeText(context, "Download cancelled", Toast.LENGTH_SHORT).show()
                    }
                }
            }
            knownDownloadStates = jobs.associate { it.id.toString() to it.state }
        }
    }
    val connectivity = context.getSystemService(Context.CONNECTIVITY_SERVICE) as android.net.ConnectivityManager
    val activeNetwork = connectivity.activeNetwork
    val capabilities = activeNetwork?.let(connectivity::getNetworkCapabilities)
    val hasValidatedInternet = capabilities?.let {
        it.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
            it.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_VALIDATED)
    } == true
    val wifiOnlyEnabled = context.getSharedPreferences("vidzap_settings", Context.MODE_PRIVATE)
        .getBoolean("downloads_wifi_only", false)
    val isWifi = MobsterNetworkPolicy.hasValidatedWifi(context)
    val queuedReason = when {
        !hasValidatedInternet -> "No validated internet connection detected. Check mobile data and app data access."
        wifiOnlyEnabled && !isWifi -> "Wi-Fi-only is enabled, so downloads are waiting for Wi-Fi. Turn it off to use 5G."
        else -> "Internet is available. Queued downloads are waiting for a free WorkManager worker."
    }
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
    val activeCount = visibleJobs.count {
        it.state == WorkInfo.State.RUNNING &&
            it.progress.getString("status") != "Waiting for a download slot"
    }
    val queuedCount = visibleJobs.count {
        it.state == WorkInfo.State.ENQUEUED ||
            (it.state == WorkInfo.State.RUNNING && it.progress.getString("status") == "Waiting for a download slot")
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = MobsterSpacing.lg, vertical = MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.lg)) {
        MobsterPageHeading(
            kicker = "OFFLINE LIBRARY",
            title = "Downloads",
            description = "$activeCount active · $queuedCount queued · up to 3 simultaneous transfers"
        )
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xxs)) {
                Text("BITTORRENT", style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.primary, fontWeight = androidx.compose.ui.text.font.FontWeight.Bold)
                Text("Peer-to-peer transfers", style = MaterialTheme.typography.titleMedium)
            }
            Button(onClick = { showAddTorrent = true }) { Text("Add torrent") }
        }
        if (wifiOnlyEnabled && !isWifi) {
            Surface(
                Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(MobsterCorners.control),
                color = MaterialTheme.colorScheme.secondaryContainer
            ) {
                Text(
                    "BitTorrent is waiting for unmetered Wi-Fi. Your mobile data will not be used.",
                    Modifier.padding(MobsterSpacing.sm),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSecondaryContainer
                )
            }
        }
        if (torrentDownloads.isEmpty()) {
            if (hasSavedTorrentTasks) {
                Column(verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                    Text("Saved torrent transfers are ready to resume.")
                    Button(onClick = { MobsterTorrentEngine.resumeAll(context) }) {
                        Text("Resume torrent transfers")
                    }
                }
            } else {
                Text("No torrent transfers. Add a magnet link to start a peer-to-peer download.")
            }
        } else {
            torrentDownloads.forEach { torrent ->
                Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(MobsterCorners.card), color = MaterialTheme.colorScheme.surface, shadowElevation = 3.dp, tonalElevation = 0.dp) {
                    Column(Modifier.fillMaxWidth().padding(MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                        Text(torrent.name, style = MaterialTheme.typography.titleMedium)
                        Text(
                            if (torrent.seeding) "Seeding · ↑ ${formatTorrentRate(torrent.uploadBytesPerSecond)}"
                            else if (torrent.paused) "Paused"
                            else "Downloading · ↓ ${formatTorrentRate(torrent.downloadBytesPerSecond)} · ↑ ${formatTorrentRate(torrent.uploadBytesPerSecond)}",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        LinearProgressIndicator(progress = { torrent.progress }, modifier = Modifier.fillMaxWidth())
                        Text(
                            "${(torrent.progress * 100).toInt()}% · ${formatTorrentBytes(torrent.downloadedBytes)} / ${formatTorrentBytes(torrent.totalBytes)}",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        Text(
                            "${torrent.connectedPeers} peers · ${torrent.connectedSeeds} seeders connected",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                            if (torrent.paused) Button(onClick = { MobsterTorrentEngine.resume(context, torrent.id) }) { Text("Resume") }
                            else OutlinedButton(onClick = { MobsterTorrentEngine.pause(torrent.id) }) { Text("Pause") }
                            TextButton(onClick = { MobsterTorrentEngine.remove(torrent.id) }) { Text("Remove task") }
                        }
                    }
                }
            }
        }
        if (showAddTorrent) {
            AlertDialog(
                onDismissRequest = { showAddTorrent = false },
                title = { Text("Add BitTorrent magnet") },
                text = {
                    Column(verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                        OutlinedTextField(
                            value = magnetDraft,
                            onValueChange = { magnetDraft = it },
                            modifier = Modifier.fillMaxWidth(),
                            label = { Text("Magnet link") },
                            placeholder = { Text("magnet:?xt=urn:btih:...") },
                            minLines = 2
                        )
                        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                            Checkbox(checked = sequentialTorrent, onCheckedChange = { sequentialTorrent = it })
                            Text("Sequential download (useful for previewing media)")
                        }
                        TextButton(
                            onClick = { torrentFilePicker.launch(arrayOf("*/*")) },
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text("Choose .torrent file")
                        }
                        Text("Files are stored in Mobster's app-private torrent folder. Removing a task does not delete downloaded files.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                },
                confirmButton = {
                    Button(
                        enabled = magnetDraft.trim().startsWith("magnet:?"),
                        onClick = {
                            runCatching {
                                MobsterTorrentEngine.addMagnet(context, magnetDraft.trim(), sequentialTorrent)
                            }.onSuccess {
                                magnetDraft = ""
                                sequentialTorrent = false
                                showAddTorrent = false
                            }.onFailure {
                                Toast.makeText(context, it.message ?: "Invalid magnet link", Toast.LENGTH_LONG).show()
                            }
                        }
                    ) { Text("Start torrent") }
                },
                dismissButton = { TextButton(onClick = { showAddTorrent = false }) { Text("Cancel") } }
            )
        }
        MobsterSectionHeading("BACKGROUND TRANSFERS",
            description = "$activeCount active · $queuedCount queued · up to 3 simultaneous downloads")
        if (queuedCount > 0) {
            Surface(
                Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(MobsterCorners.card),
                color = MaterialTheme.colorScheme.secondaryContainer
            ) {
                Text(queuedReason, Modifier.padding(MobsterSpacing.md), style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSecondaryContainer)
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
            OutlinedButton(
                modifier = Modifier.heightIn(min = MobsterTouchTarget.minimum),
                onClick = { DownloadTaskManager.pauseAll(context, visibleJobs); Toast.makeText(context, "All active downloads paused", Toast.LENGTH_SHORT).show() },
                enabled = visibleJobs.any { it.state == WorkInfo.State.RUNNING || it.state == WorkInfo.State.ENQUEUED }
            ) { Text("Pause all") }
            OutlinedButton(
                modifier = Modifier.heightIn(min = MobsterTouchTarget.minimum),
                onClick = { DownloadTaskManager.resumeAll(context, visibleJobs); Toast.makeText(context, "Resuming paused downloads", Toast.LENGTH_SHORT).show() },
                enabled = visibleJobs.any {
                    (it.state == WorkInfo.State.SUCCEEDED && it.outputData.getString("status") == "paused") ||
                        (it.state == WorkInfo.State.ENQUEUED &&
                            runCatching { File(DownloadTaskManager.dataFor(it, context).getString(DownloadWorker.KEY_JOB_DIR) ?: "", "control").readText().trim() }.getOrNull() == "pause")
                }
            ) { Text("Resume all") }
            TextButton(
                modifier = Modifier.heightIn(min = MobsterTouchTarget.minimum),
                onClick = { DownloadTaskManager.cancelAll(context, visibleJobs); Toast.makeText(context, "Cancelling active downloads…", Toast.LENGTH_SHORT).show() },
                enabled = jobs.any { it.state == WorkInfo.State.RUNNING || it.state == WorkInfo.State.ENQUEUED }
            ) { Text("Cancel all") }
        }
        Text("Transfers survive app restarts. Removing a task here only hides its history entry; saved files and partial data are left untouched.")
        if (visibleJobs.isEmpty()) Text("No background downloads yet.")
        visibleJobs.sortedByDescending { it.runAttemptCount }.forEach { work ->
            val jobData = DownloadTaskManager.dataFor(work, context)
            val name = jobData.getString(DownloadWorker.KEY_TITLE) ?: "Vidzap download"
            val scheduledAt = jobData.getLong(DownloadWorker.KEY_SCHEDULED_AT, 0L)
            val scheduledLabel = if (scheduledAt > System.currentTimeMillis()) {
                java.text.DateFormat.getDateTimeInstance().format(java.util.Date(scheduledAt))
            } else null
            val paused = work.state == WorkInfo.State.SUCCEEDED && work.outputData.getString("status") == "paused"
            val percent = when {
                paused || work.state == WorkInfo.State.FAILED || work.state == WorkInfo.State.SUCCEEDED ->
                    work.outputData.getInt("percent", work.progress.getInt("percent", 0))
                else -> work.progress.getInt("percent", 0)
            }.coerceIn(0, 100)
            val failed = work.state == WorkInfo.State.FAILED
            val running = work.state == WorkInfo.State.RUNNING || work.state == WorkInfo.State.ENQUEUED
            val status = when {
                paused -> "Paused"
                work.outputData.getString("status") == "cancelled" -> "Cancelled"
                failed -> work.outputData.getString("error") ?: "Failed"
                work.state == WorkInfo.State.SUCCEEDED -> "Completed"
                work.state == WorkInfo.State.CANCELLED -> "Cancelled"
                work.state == WorkInfo.State.ENQUEUED -> when {
                    scheduledLabel != null -> "Scheduled for $scheduledLabel"
                    !hasValidatedInternet -> "Waiting for internet connection"
                    wifiOnlyEnabled && !isWifi -> "Waiting for Wi-Fi · Wi-Fi-only is enabled"
                    else -> "Queued · waiting for a free download worker"
                }
                else -> work.progress.getString("status") ?: work.state.toString().lowercase()
            }
            Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(MobsterCorners.panel), color = MaterialTheme.colorScheme.surface, shadowElevation = 3.dp, tonalElevation = 0.dp) {
                Column(Modifier.fillMaxWidth().padding(MobsterSpacing.lg), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                    val sourceUrl = DownloadTaskManager.dataFor(work, context)
                        .getString(DownloadWorker.KEY_URL).orEmpty()
                    val thumbnailUrl = DownloadTaskManager.dataFor(work, context)
                        .getString(DownloadWorker.KEY_THUMBNAIL)
                        ?.takeIf { it.startsWith("https://") || it.startsWith("http://") }
                        ?: mobsterDownloadThumbnail(sourceUrl)
                    Row(
                        Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.md),
                        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically
                    ) {
                        Box(
                            Modifier.size(width = 104.dp, height = 68.dp)
                                .clip(RoundedCornerShape(MobsterCorners.control))
                                .background(MaterialTheme.colorScheme.surfaceVariant),
                            contentAlignment = androidx.compose.ui.Alignment.Center
                        ) {
                            if (thumbnailUrl != null) {
                                AsyncImage(
                                    model = thumbnailUrl,
                                    contentDescription = "$name thumbnail",
                                    modifier = Modifier.fillMaxSize(),
                                    contentScale = ContentScale.Crop
                                )
                            } else {
                                Icon(
                                    Icons.Outlined.PlayArrow,
                                    contentDescription = null,
                                    tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                    modifier = Modifier.size(28.dp)
                                )
                            }
                        }
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xxs)) {
                            Text(name, style = MaterialTheme.typography.titleMedium, maxLines = 2)
                            Text(status, style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2)
                        }
                    }
                    val subtitleUris = work.outputData.getString("subtitle_uris")
                        ?.lineSequence()?.map(String::trim)?.filter(String::isNotBlank)?.toList().orEmpty()
                    if (subtitleUris.isNotEmpty()) {
                        Text("Available subtitles", style = MaterialTheme.typography.labelLarge,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Row(horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xxs)) {
                            subtitleUris.forEachIndexed { index, rawUri ->
                                TextButton(onClick = {
                                    val subtitleUri = Uri.parse(rawUri)
                                    val intent = Intent(Intent.ACTION_VIEW).apply {
                                        setDataAndType(subtitleUri,
                                            context.contentResolver.getType(subtitleUri) ?: "text/plain")
                                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                    }
                                    runCatching { context.startActivity(intent) }
                                }) { Text("Subtitle ${index + 1}") }
                            }
                        }
                    }
                    when {
                        work.state == WorkInfo.State.ENQUEUED || work.state == WorkInfo.State.BLOCKED ||
                            (work.state == WorkInfo.State.RUNNING && percent == 0) ->
                            LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                        else -> LinearProgressIndicator(
                            progress = { percent / 100f },
                            modifier = Modifier.fillMaxWidth()
                        )
                    }
                    Text(
                        when {
                            work.state == WorkInfo.State.SUCCEEDED && work.outputData.getString("status") == "completed" -> "100% complete"
                            paused -> "$percent% downloaded · paused"
                            failed -> "$percent% downloaded before failure"
                            work.state == WorkInfo.State.CANCELLED || work.outputData.getString("status") == "cancelled" -> "$percent% · cancelled"
                            work.state == WorkInfo.State.ENQUEUED || work.state == WorkInfo.State.BLOCKED -> "Waiting to start"
                            else -> "$percent% downloaded"
                        },
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                        if (running) TextButton(onClick = {
                            DownloadTaskManager.pause(context, work)
                            Toast.makeText(context, "Download paused", Toast.LENGTH_SHORT).show()
                        }) { Text("Pause") }
                        if (running) TextButton(onClick = {
                            DownloadTaskManager.cancel(context, work)
                            Toast.makeText(context, "Download cancelled", Toast.LENGTH_SHORT).show()
                        }) { Text("Cancel") }
                        if (paused || failed || work.state == WorkInfo.State.CANCELLED ||
                            work.outputData.getString("status") == "cancelled") Button(onClick = {
                            DownloadTaskManager.resume(context, work)
                            Toast.makeText(context, if (paused) "Download resumed" else "Retrying download", Toast.LENGTH_SHORT).show()
                        }) { Text(if (paused) "Resume" else "Retry") }
                        if (work.state == WorkInfo.State.ENQUEUED) OutlinedButton(onClick = {
                            DownloadTaskManager.restartQueued(context, work)
                            Toast.makeText(context, "Download returned to queue", Toast.LENGTH_SHORT).show()
                        }) { Text("Restart queued") }
                        val terminal = work.state == WorkInfo.State.SUCCEEDED ||
                            work.state == WorkInfo.State.FAILED || work.state == WorkInfo.State.CANCELLED
                        if (terminal) TextButton(onClick = {
                            DownloadTaskManager.hideFromHistory(context, work.id)
                            hiddenIds = hiddenIds + work.id.toString()
                            Toast.makeText(context, "Removed from download history", Toast.LENGTH_SHORT).show()
                        }) { Text("Remove from history") }
                    }
                }
            }
        }
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            MobsterSectionHeading("SAVED FILES", modifier = Modifier.weight(1f),
                description = "Files stored on this device")
            TextButton(onClick = { refresh++ }) {
                Text("Refresh", color = MaterialTheme.colorScheme.primary)
            }
        }
        if (items.isEmpty()) Text("No Mobster downloads found yet.")
        items.forEach { (uri, name) ->
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(MobsterCorners.card),
                color = MaterialTheme.colorScheme.surface,
                shadowElevation = 2.dp,
                tonalElevation = 0.dp
            ) {
                Row(
                    Modifier.padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.sm),
                    verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)
                ) {
                    Text(name, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium,
                        maxLines = 2)
                    DownloadQuickAction(Icons.Outlined.PlayArrow, "Play") {
                        val intent = Intent(Intent.ACTION_VIEW).apply {
                            setDataAndType(uri, context.contentResolver.getType(uri) ?: "*/*")
                            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        }
                        runCatching { context.startActivity(intent) }
                    }
                    DownloadQuickAction(Icons.Outlined.Share, "Share") {
                        val mime = context.contentResolver.getType(uri) ?: "*/*"
                        val shareIntent = Intent(Intent.ACTION_SEND).apply {
                            type = mime
                            putExtra(Intent.EXTRA_STREAM, uri)
                            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        }
                        runCatching { context.startActivity(Intent.createChooser(shareIntent, "Share download")) }
                    }
                    DownloadQuickAction(Icons.Outlined.Info, "Info") {
                        val mime = context.contentResolver.getType(uri) ?: "Unknown file type"
                        Toast.makeText(context, "$name · $mime", Toast.LENGTH_LONG).show()
                    }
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

private fun isMediaSessionAccessEnabled(context: android.content.Context): Boolean {
    val expected = ComponentName(context, MediaSessionCaptureService::class.java).flattenToString()
    val enabled = Settings.Secure.getString(
        context.contentResolver,
        "enabled_notification_listeners"
    ).orEmpty()
    return enabled.split(':').any {
        ComponentName.unflattenFromString(it)?.flattenToString()?.equals(expected, ignoreCase = true) == true
    }
}

private data class ExtractorPluginItem(
    val name: String,
    val enabled: Boolean,
    val sizeBytes: Long,
    val valid: Boolean = true,
    val compatible: Boolean = true,
    val validationError: String? = null
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(
    darkMode: Boolean,
    onThemeChange: (Boolean) -> Unit,
    onOpenAccount: () -> Unit = {}
) {
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("vidzap_settings", 0) }
    val profilePrefs = remember { context.getSharedPreferences("mobster_profile", 0) }
    val accountName = remember { profilePrefs.getString("display_name", "Mobster user") ?: "Mobster user" }
    val accountScope = rememberCoroutineScope()
    val pluginDirectory = remember { File(context.filesDir, "yt-dlp-plugins") }
    var pluginItems by remember { mutableStateOf(emptyList<ExtractorPluginItem>()) }
    var pluginStatus by remember { mutableStateOf("Checking installed extractor plugins…") }
    var showPluginTrustDialog by remember { mutableStateOf(false) }
    var pluginToRemove by remember { mutableStateOf<String?>(null) }
    var showAboutDialog by remember { mutableStateOf(false) }
    var quality by remember { mutableStateOf(prefs.getString("default_quality", "Best available") ?: "Best available") }
    var location by remember { mutableStateOf(prefs.getString("download_location", "Downloads/Vidzap") ?: "Downloads/Vidzap") }
    var wifiOnlyDownloads by remember { mutableStateOf(prefs.getBoolean("downloads_wifi_only", false)) }
    var downloadRecommendations by remember {
        mutableStateOf(
            prefs.getBoolean(DownloadRecommendationWorker.KEY_ENABLED, true) &&
                androidx.core.app.NotificationManagerCompat.from(context).areNotificationsEnabled()
        )
    }
    val downloadRecommendationPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        val canNotify = granted && androidx.core.app.NotificationManagerCompat.from(context).areNotificationsEnabled()
        downloadRecommendations = canNotify
        prefs.edit().putBoolean(DownloadRecommendationWorker.KEY_ENABLED, canNotify).apply()
        if (canNotify) DownloadRecommendationWorker.scheduleCheck(context)
        Toast.makeText(
            context,
            if (canNotify) "Smart download suggestions enabled" else "Allow Mobster notifications to receive download suggestions",
            Toast.LENGTH_SHORT
        ).show()
    }
    fun updateDownloadRecommendations(enabled: Boolean) {
        if (!enabled) {
            downloadRecommendations = false
            prefs.edit().putBoolean(DownloadRecommendationWorker.KEY_ENABLED, false).apply()
        } else if (android.os.Build.VERSION.SDK_INT >= 33 &&
            context.checkSelfPermission("android.permission.POST_NOTIFICATIONS") != android.content.pm.PackageManager.PERMISSION_GRANTED
        ) {
            downloadRecommendationPermissionLauncher.launch("android.permission.POST_NOTIFICATIONS")
        } else if (!androidx.core.app.NotificationManagerCompat.from(context).areNotificationsEnabled()) {
            context.startActivity(
                Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
            )
        } else {
            downloadRecommendations = true
            prefs.edit().putBoolean(DownloadRecommendationWorker.KEY_ENABLED, true).apply()
            DownloadRecommendationWorker.scheduleCheck(context)
        }
    }
    fun updateWifiOnlyDownloads(enabled: Boolean) {
        wifiOnlyDownloads = enabled
        prefs.edit().putBoolean("downloads_wifi_only", enabled).apply()
        MobsterTorrentTransferJobService.refreshNetworkRequirement(context)
        // WorkManager snapshots constraints when a request is enqueued. Rebuild
        // only unpaused queued jobs so turning Wi-Fi-only off can release them
        // onto mobile data, and turning it on tightens their network policy.
        accountScope.launch {
            val queued = withContext(Dispatchers.IO) {
                WorkManager.getInstance(context).getWorkInfosByTag(DownloadWorker.TAG).get()
            }
            queued.filter { work ->
                work.state == WorkInfo.State.ENQUEUED && runCatching {
                    val dir = DownloadTaskManager.dataFor(work, context)
                        .getString(DownloadWorker.KEY_JOB_DIR) ?: return@runCatching false
                    val command = File(dir, "control").takeIf { it.isFile }
                        ?.readText()?.trim()?.lowercase()
                    command.isNullOrBlank()
                }.getOrDefault(false)
            }.forEach { DownloadTaskManager.restartQueued(context, it) }
        }
    }
    var autoDetect by remember {
        mutableStateOf(
            prefs.getBoolean("auto_detect", false) &&
                prefs.getBoolean("accessibility_disclosure_accepted", false)
        )
    }
    var showAccessibilityDisclosure by remember { mutableStateOf(false) }
    var qualityOpen by remember { mutableStateOf(false) }
    val customTree = remember { prefs.getString("download_tree_uri", null) }
    var customFolderName by remember { mutableStateOf(customTree?.let {
        DocumentFile.fromTreeUri(context, Uri.parse(it))?.name
    } ?: "") }
    var accessibilityEnabled by remember { mutableStateOf(isMediaAccessibilityEnabled(context)) }
    var mediaSessionAccessEnabled by remember { mutableStateOf(isMediaSessionAccessEnabled(context)) }
    var recommendationModelStatus by remember {
        mutableStateOf(FeedEngagement.referenceRankerSummary(context))
    }
    suspend fun refreshPluginInventory() {
        val raw = withContext(Dispatchers.IO) {
            ensureVidzapPython(context)
            Python.getInstance().getModule("ytdlp_bridge")
                .callAttr("plugin_inventory", pluginDirectory.absolutePath).toString()
        }
        val json = JSONObject(raw)
        val rows = mutableListOf<ExtractorPluginItem>()
        fun append(arrayName: String, enabled: Boolean) {
            val array = json.optJSONArray(arrayName) ?: return
            for (index in 0 until array.length()) {
                val item = array.optJSONObject(index) ?: continue
                val name = item.optString("name")
                if (name.isNotBlank()) rows.add(
                    ExtractorPluginItem(name, enabled, item.optLong("size_bytes", 0L), item.optBoolean("valid", false), item.optBoolean("compatible", true), (item.optString("validation_error").takeIf { it.isNotBlank() } ?: item.optString("compatibility_error").takeIf { it.isNotBlank() }))
                )
            }
        }
        append("enabled", true)
        append("disabled", false)
        pluginItems = rows
        val pending = json.optJSONObject("pending_change")
        val pendingAction = pending?.optString("action")?.takeIf { !it.isNullOrBlank() }
        val loadError = json.optString("load_error").takeIf { it.isNotBlank() }
        val pendingLabel = when {
            loadError != null -> " · Plugin activation failed: " + loadError
            json.optBoolean("restart_required") -> " · Restart required" + (pendingAction?.let { " ($it)" } ?: "")
            json.optBoolean("runtime_configured") -> " · Runtime registry active"
            else -> " · Runtime registry not initialized"
        }
        pluginStatus = "yt-dlp " + json.optString("yt_dlp_version", "unknown") + " · " +
            "${rows.count { it.enabled }} enabled · ${rows.count { !it.enabled }} disabled · " +
            "${rows.count { it.valid }} valid archives · ${rows.count { it.valid && it.compatible }} compatible · " +
            "${json.optInt("loaded_extractor_plugin_count")} custom extractor classes loaded" + pendingLabel
    }
    val pluginPicker = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri ->
        if (uri != null) accountScope.launch {
            val temporary = File(context.cacheDir, "mobster-plugin-${System.nanoTime()}.zip")
            try {
                pluginStatus = "Validating plugin archive…"
                val displayName = DocumentFile.fromSingleUri(context, uri)?.name ?: "custom-extractor.zip"
                val result = withContext(Dispatchers.IO) {
                    context.contentResolver.openInputStream(uri)?.use { input ->
                        temporary.outputStream().use { output ->
                            val buffer = ByteArray(64 * 1024)
                            var total = 0
                            while (true) {
                                val count = input.read(buffer)
                                if (count < 0) break
                                total += count
                                require(total <= 25 * 1024 * 1024) { "Plugin archive exceeds the 25 MB limit." }
                                output.write(buffer, 0, count)
                            }
                        }
                    } ?: error("Could not read the selected plugin archive.")
                    ensureVidzapPython(context)
                    val raw = Python.getInstance().getModule("ytdlp_bridge")
                        .callAttr("install_plugin_archive", temporary.absolutePath,
                            pluginDirectory.absolutePath, displayName).toString()
                    JSONObject(raw)
                }
                require(result.optBoolean("ok")) { result.optString("error", "Plugin installation failed.") }
                refreshPluginInventory()
                pluginStatus += " · Restart Mobster to activate the installed plugin."
                Toast.makeText(context, "Extractor plugin installed.", Toast.LENGTH_SHORT).show()
            } catch (error: Exception) {
                pluginStatus = error.localizedMessage ?: "Plugin installation failed."
                Toast.makeText(context, pluginStatus, Toast.LENGTH_LONG).show()
            } finally {
                temporary.delete()
            }
        }
    }
    LaunchedEffect(Unit) {
        runCatching { refreshPluginInventory() }
            .onFailure { pluginStatus = it.localizedMessage ?: "Could not read plugin inventory." }
    }
    val referenceModelPicker = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri ->
        if (uri != null) {
            val imported = runCatching {
                val rawModel = context.contentResolver.openInputStream(uri)
                    ?.bufferedReader()?.use { reader ->
                        buildString {
                            val chunk = CharArray(8192)
                            while (true) {
                                val count = reader.read(chunk)
                                if (count < 0) break
                                require(length + count <= 512 * 1024) {
                                    "Recommendation model file is too large."
                                }
                                append(chunk, 0, count)
                            }
                        }
                    } ?: error("Could not read the selected model file.")
                require(FeedEngagement.installReferenceRankerModel(context, rawModel)) {
                    "This is not a supported Mobster recommendation model."
                }
                recommendationModelStatus = FeedEngagement.referenceRankerSummary(context)
            }
            imported.onSuccess {
                Toast.makeText(context, "Recommendation model imported.", Toast.LENGTH_SHORT).show()
            }.onFailure { error ->
                Toast.makeText(context, error.localizedMessage ?: "Model import failed.", Toast.LENGTH_LONG).show()
            }
        }
    }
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
    val accessibilitySettingsLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) {
        accessibilityEnabled = isMediaAccessibilityEnabled(context)
        if (!accessibilityEnabled) {
            autoDetect = false
            prefs.edit().putBoolean("auto_detect", false).apply()
        }
    }
    val requestAccessibilitySetup = {
        if (prefs.getBoolean("accessibility_disclosure_accepted", false)) {
            autoDetect = true
            prefs.edit().putBoolean("auto_detect", true).apply()
            if (!accessibilityEnabled) {
                accessibilitySettingsLauncher.launch(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
            }
        } else {
            showAccessibilityDisclosure = true
        }
    }
    val mediaSessionSettingsLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { mediaSessionAccessEnabled = isMediaSessionAccessEnabled(context) }
    val qualities = listOf("Best available", "1080p", "720p", "480p", "360p", "Audio only")
    val powerManager = remember { context.getSystemService(android.content.Context.POWER_SERVICE) as PowerManager }
    val batteryUnrestricted = remember {
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M)
            powerManager.isIgnoringBatteryOptimizations(context.packageName)
        else true
    }

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = MobsterSpacing.lg, vertical = MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.lg)
    ) {
        MobsterPageHeading(
            kicker = "MAKE IT YOURS",
            title = "Settings",
            description = "Make Mobster work the way you want."
        )

        Surface(
            onClick = onOpenAccount,
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(MobsterCorners.panel),
            color = MaterialTheme.colorScheme.surface,
            shadowElevation = 4.dp,
            tonalElevation = 0.dp
        ) {
            Row(
                Modifier.fillMaxWidth().padding(MobsterSpacing.lg),
                verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.md)
            ) {
                Surface(
                    shape = RoundedCornerShape(50),
                    color = MaterialTheme.colorScheme.primaryContainer,
                    modifier = Modifier.size(52.dp)
                ) {
                    Box(contentAlignment = androidx.compose.ui.Alignment.Center) {
                        Text(
                            accountName.firstOrNull()?.uppercase() ?: "M",
                            style = MaterialTheme.typography.titleLarge,
                            color = MaterialTheme.colorScheme.onPrimaryContainer
                        )
                    }
                }
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xxs)) {
                    Text("ACCOUNT", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
                    Text(accountName, style = MaterialTheme.typography.titleMedium)
                    Text("Profile, saved videos and YouTube account", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Text("›", style = MaterialTheme.typography.headlineMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }

        SettingsGroup("GENERAL") {
            SettingsPreferenceRow(
                "Appearance",
                if (darkMode) "Dark mode" else "Light mode",
                trailing = {
                    Switch(checked = darkMode, onCheckedChange = onThemeChange)
                }
            ) {
                onThemeChange(!darkMode)
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.55f))
            SettingsPreferenceRow("Language", "System default") { }
        }

        SettingsGroup("RECOMMENDATIONS · ADVANCED") {
            Text(
                "Mobster learns from your Home and Shorts activity. A reference model can be imported after it has been trained from real, ordered VidMate feed observations.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Text(
                recommendationModelStatus,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            OutlinedButton(
                onClick = { referenceModelPicker.launch(arrayOf("application/json", "text/json", "text/*")) },
                modifier = Modifier.fillMaxWidth()
            ) {
                Text("Import calibrated recommendation model")
            }
        }

        SettingsGroup("EXTRACTOR PLUGINS") {
            Text(
                "Optional yt-dlp extractor and postprocessor plugins can extend site support. Archives are validated and staged atomically; install, enable, disable and remove changes apply after a restart. Plugin code is executable, is not sandboxed, and can access app data and the network. Install only code you trust.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Text(pluginStatus, style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            pluginItems.forEach { plugin ->
                Row(
                    Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = androidx.compose.ui.Alignment.CenterVertically
                ) {
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(plugin.name, style = MaterialTheme.typography.bodyMedium)
                        Text(
                            (if (plugin.enabled) "Enabled" else "Disabled") +
                                " · " + android.text.format.Formatter.formatShortFileSize(context, plugin.sizeBytes) +
                                when {
                                    !plugin.valid -> " · Invalid archive"
                                    !plugin.compatible -> " · yt-dlp incompatible"
                                    else -> " · Archive valid"
                                },
                            style = MaterialTheme.typography.labelSmall,
                            color = if (plugin.valid && plugin.compatible) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.error
                        )
                        if ((!plugin.valid || !plugin.compatible) && !plugin.validationError.isNullOrBlank()) {
                            Text(plugin.validationError, style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.error)
                        }
                    }
                    TextButton(enabled = plugin.enabled || (plugin.valid && plugin.compatible), onClick = {
                        accountScope.launch {
                            try {
                                withContext(Dispatchers.IO) {
                                    ensureVidzapPython(context)
                                    Python.getInstance().getModule("ytdlp_bridge")
                                        .callAttr("set_plugin_enabled", plugin.name, !plugin.enabled,
                                            pluginDirectory.absolutePath).toString()
                                }
                                refreshPluginInventory()
                                pluginStatus += " · Restart Mobster to apply this change."
                            } catch (error: Exception) {
                                Toast.makeText(context, error.localizedMessage ?: "Plugin update failed.", Toast.LENGTH_LONG).show()
                            }
                        }
                    }) { Text(if (plugin.enabled) "Disable" else "Enable") }
                    TextButton(onClick = { pluginToRemove = plugin.name }) { Text("Remove") }
                }
            }
            OutlinedButton(
                onClick = { showPluginTrustDialog = true },
                modifier = Modifier.fillMaxWidth()
            ) {
                Text("Install extractor plugin ZIP")
            }
        }

        SettingsGroup("DOWNLOADS") {
            SettingsPreferenceRow(
                "Download on Wi-Fi only",
                if (wifiOnlyDownloads) "Queued and resumed downloads wait for a Wi-Fi connection before starting" else "Downloads may use mobile data",
                trailing = {
                    Switch(checked = wifiOnlyDownloads, onCheckedChange = ::updateWifiOnlyDownloads)
                },
                onClick = { updateWifiOnlyDownloads(!wifiOnlyDownloads) }
            )
            SettingsPreferenceRow(
                "Smart download suggestions",
                if (downloadRecommendations) "Occasional suggestions based on videos you watch, replay or save" else "Disabled",
                trailing = {
                    Switch(checked = downloadRecommendations, onCheckedChange = ::updateDownloadRecommendations)
                },
                onClick = { updateDownloadRecommendations(!downloadRecommendations) }
            )
            ExposedDropdownMenuBox(expanded = qualityOpen, onExpandedChange = { qualityOpen = !qualityOpen }) {
                TextField(
                    value = quality, onValueChange = {}, readOnly = true,
                    label = { Text("Default quality") },
                    modifier = Modifier.fillMaxWidth().menuAnchor(),
                    shape = RoundedCornerShape(MobsterCorners.control),
                    colors = TextFieldDefaults.colors(
                        focusedContainerColor = MaterialTheme.colorScheme.surface,
                        unfocusedContainerColor = MaterialTheme.colorScheme.surface,
                        focusedIndicatorColor = androidx.compose.ui.graphics.Color.Transparent,
                        unfocusedIndicatorColor = androidx.compose.ui.graphics.Color.Transparent
                    )
                )
                ExposedDropdownMenu(expanded = qualityOpen, onDismissRequest = { qualityOpen = false }) {
                    qualities.forEach { item ->
                        DropdownMenuItem(text = { Text(item) }, onClick = {
                            quality = item
                            prefs.edit().putString("default_quality", item).apply()
                            qualityOpen = false
                        })
                    }
                }
            }
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Storage path", style = MaterialTheme.typography.titleSmall)
                Text(
                    if (customFolderName.isNotBlank()) customFolderName else location,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton(onClick = { folderPicker.launch(null) }) { Text("Choose folder") }
                    if (customFolderName.isNotBlank()) {
                        TextButton(onClick = {
                            prefs.edit().remove("download_tree_uri").putString("download_location", "Downloads/Vidzap").apply()
                            customFolderName = ""
                            location = "Downloads/Vidzap"
                        }) { Text("Reset") }
                    }
                }
            }
        }

        SettingsGroup("AUTOMATIC DETECTION") {
            SettingsPreferenceRow(
                "Detect media in other apps",
                if (autoDetect) "Enabled" else "Disabled",
                trailing = {
                    Switch(checked = autoDetect, onCheckedChange = { enabled ->
                        if (enabled) {
                            requestAccessibilitySetup()
                        } else {
                            autoDetect = false
                            prefs.edit().putBoolean("auto_detect", false).apply()
                        }
                    })
                }
            )
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.55f))
            Text(
                if (accessibilityEnabled) "Accessibility service is enabled." else "Accessibility service needs to be enabled in Android Settings.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Text(
                "Mobster can only inspect information an app exposes through Android's accessibility interface. It cannot read another app's private player data or decrypt its HTTPS traffic.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            androidx.compose.material3.Button(
                onClick = { requestAccessibilitySetup() },
                modifier = Modifier.fillMaxWidth()
            ) { Text(if (accessibilityEnabled) "Review accessibility access" else "Enable accessibility detection") }
        }

        if (showPluginTrustDialog) {
            AlertDialog(
                onDismissRequest = { showPluginTrustDialog = false },
                title = { Text("Install trusted plugin code?") },
                text = {
                    Text("yt-dlp plugins are executable Python code. They are not sandboxed and may access app-private data and network connections. Only continue if you trust the plugin source.")
                },
                confirmButton = {
                    TextButton(onClick = {
                        showPluginTrustDialog = false
                        pluginPicker.launch(arrayOf("application/zip", "application/x-zip-compressed", "application/octet-stream", "*/*"))
                    }) { Text("I trust this plugin") }
                },
                dismissButton = {
                    TextButton(onClick = { showPluginTrustDialog = false }) { Text("Cancel") }
                }
            )
        }
        if (pluginToRemove != null) {
            val target = pluginToRemove!!
            AlertDialog(
                onDismissRequest = { pluginToRemove = null },
                title = { Text("Remove extractor plugin?") },
                text = { Text("Remove $target from Mobster's private plugin directory? Restart Mobster to unload code already imported by this session.") },
                confirmButton = {
                    TextButton(onClick = {
                        pluginToRemove = null
                        accountScope.launch {
                            try {
                                withContext(Dispatchers.IO) {
                                    ensureVidzapPython(context)
                                    Python.getInstance().getModule("ytdlp_bridge")
                                        .callAttr("remove_plugin_archive", target, pluginDirectory.absolutePath).toString()
                                }
                                refreshPluginInventory()
                                pluginStatus += " · Restart Mobster to unload removed plugin code."
                            } catch (error: Exception) {
                                Toast.makeText(context, error.localizedMessage ?: "Plugin removal failed.", Toast.LENGTH_LONG).show()
                            }
                        }
                    }) { Text("Remove") }
                },
                dismissButton = { TextButton(onClick = { pluginToRemove = null }) { Text("Cancel") } }
            )
        }
        if (showAccessibilityDisclosure) {
            AlertDialog(
                onDismissRequest = { showAccessibilityDisclosure = false },
                title = { Text("Allow media detection in other apps?") },
                text = {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("To find media while you use another app, Mobster reads text, content descriptions and URLs that the active app exposes through Android's Accessibility interface.")
                        Text("This information is processed on this device to identify a supported page. Mobster does not upload scanned screen text to a Mobster server. When you ask Mobster to inspect a candidate, it contacts the source website to check whether downloadable formats are available.")
                        Text("This does not reveal hidden player requests, private app files, or encrypted HTTPS traffic. Many native apps do not expose a usable media URL, so detection is not guaranteed. You can switch detection off at any time.")
                    }
                },
                confirmButton = {
                    TextButton(onClick = {
                        prefs.edit()
                            .putBoolean("accessibility_disclosure_accepted", true)
                            .putBoolean("auto_detect", true)
                            .apply()
                        autoDetect = true
                        showAccessibilityDisclosure = false
                        if (!accessibilityEnabled) {
                            accessibilitySettingsLauncher.launch(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
                        }
                    }) { Text("Continue") }
                },
                dismissButton = {
                    TextButton(onClick = { showAccessibilityDisclosure = false }) { Text("Cancel") }
                }
            )
        }

        SettingsGroup("MEDIA SESSION DETECTION") {
            Text(
                if (mediaSessionAccessEnabled) "Media session access is enabled." else "Media session access is not enabled.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Text(
                "Some apps publish the current media item's URI through Android's playback session. Mobster can use that URI when available. This does not reveal private player URLs from apps that do not publish them.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Button(
                onClick = {
                    mediaSessionSettingsLauncher.launch(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
                },
                modifier = Modifier.fillMaxWidth()
            ) { Text(if (mediaSessionAccessEnabled) "Review media session access" else "Enable media session access") }
        }

        SettingsGroup("BACKGROUND ACTIVITY") {
            Text(
                if (batteryUnrestricted) "Battery optimisation is not restricting Mobster." else "Battery optimisation may delay background detection and queued work.",
                style = MaterialTheme.typography.bodyMedium
            )
            Text(
                "Android and device manufacturers can still stop background services. Force-stopping Mobster disables its services until you open it again.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            TextButton(onClick = {
                try {
                    context.startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                } catch (_: Exception) {
                    context.startActivity(Intent(Settings.ACTION_SETTINGS))
                }
            }) { Text("Manage battery optimisation") }
        }

        SettingsGroup("NOTIFICATIONS") {
            SettingsPreferenceRow(
                "Download notifications",
                if (androidx.core.app.NotificationManagerCompat.from(context).areNotificationsEnabled())
                    "Progress, completion and smart offline-download suggestions"
                else "Notifications are blocked. Tap to open Android notification settings."
            ) {
                context.startActivity(
                    Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                        .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
                )
            }
        }
        SettingsGroup("HELP & SUPPORT") {
            SettingsPreferenceRow("Source repository", "View Mobster on GitHub") {
                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://github.com/inzyhere/UniversalVideoExtractor")))
            }
        }
        SettingsGroup("ABOUT") {
            SettingsPreferenceRow("About Mobster", "Version 0.5.1 · App information") {
                showAboutDialog = true
            }
        }
    }
    if (showAboutDialog) {
        AlertDialog(
            onDismissRequest = { showAboutDialog = false },
            title = { Text("About Mobster") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                    Text("A lightweight video discovery and download app.")
                    Text("Version 0.5.1", style = MaterialTheme.typography.labelLarge,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text("Built with Android, Kotlin, Jetpack Compose and yt-dlp.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            },
            confirmButton = {
                TextButton(onClick = { showAboutDialog = false }) { Text("Close") }
            },
            dismissButton = {
                TextButton(onClick = {
                    showAboutDialog = false
                    context.startActivity(Intent(Intent.ACTION_VIEW,
                        Uri.parse("https://github.com/inzyhere/UniversalVideoExtractor")))
                }) { Text("Source code") }
            }
        )
    }
}

@Composable
private fun SettingsGroup(title: String, content: @Composable androidx.compose.foundation.layout.ColumnScope.() -> Unit) {
    MobsterSettingsPanel(title = title, content = content)
}

@Composable
private fun SettingsPreferenceRow(
    title: String,
    summary: String,
    trailing: @Composable () -> Unit = { Text("›", style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.onSurfaceVariant) },
    onClick: () -> Unit = {}
) {
    Surface(onClick = onClick, color = androidx.compose.ui.graphics.Color.Transparent) {
        Row(Modifier.fillMaxWidth().heightIn(min = MobsterTouchTarget.minimum), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xxs)) {
                Text(title, style = MaterialTheme.typography.bodyLarge)
                Text(summary, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            trailing()
        }
    }
}

@Composable
fun AboutScreen() {
    val context = LocalContext.current
    fun open(url: String) {
        try { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) } catch (_: Exception) { }
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(24.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
        MobsterPageHeading(
            kicker = "THE APP",
            title = "About Mobster",
            description = "A lightweight video downloader built with Android, Kotlin, Jetpack Compose and yt-dlp."
        )
        Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(MobsterCorners.panel), color = MaterialTheme.colorScheme.surface, shadowElevation = 3.dp, tonalElevation = 0.dp) {
            Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
                Text("Developer", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
                Text("inzyhere", style = MaterialTheme.typography.titleLarge)
                Text("Independent developer · Creator of Mobster")
            }
        }
        TextButton(onClick = { open("https://github.com/inzyhere") }, modifier = Modifier.fillMaxWidth()) { Text("GitHub profile · @inzyhere") }
        Button(onClick = { open("https://github.com/inzyhere/UniversalVideoExtractor") }, modifier = Modifier.fillMaxWidth()) { Text("Mobster source repository") }
        Text("Version 0.5.1 · FFmpeg stream merging", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}


private fun formatTorrentBytes(bytes: Long): String {
    if (bytes <= 0L) return "0 B"
    val units = listOf("B", "KB", "MB", "GB", "TB")
    var value = bytes.toDouble()
    var unit = 0
    while (value >= 1024.0 && unit < units.lastIndex) {
        value /= 1024.0
        unit++
    }
    return String.format(java.util.Locale.US, "%.1f %s", value, units[unit])
}

private fun formatTorrentRate(bytesPerSecond: Int): String =
    formatTorrentBytes(bytesPerSecond.toLong()) + "/s"


private fun mobsterDownloadThumbnail(rawUrl: String): String? {
    val uri = runCatching { Uri.parse(rawUrl) }.getOrNull() ?: return null
    val host = uri.host.orEmpty().lowercase()
    val id = when {
        host == "youtu.be" -> uri.lastPathSegment
        host == "youtube.com" || host.endsWith(".youtube.com") ->
            uri.getQueryParameter("v") ?: run {
                val segments = uri.pathSegments
                if (segments.size >= 2 && segments.first() in setOf("shorts", "embed", "live")) {
                    segments[1]
                } else null
            }
        else -> null
    }
    return id?.takeIf { it.matches(Regex("[A-Za-z0-9_-]{6,20}")) }
        ?.let { "https://i.ytimg.com/vi/$it/hqdefault.jpg" }
}


@Composable
private fun DownloadQuickAction(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    description: String,
    onClick: () -> Unit
) {
    Surface(
        onClick = onClick,
        shape = RoundedCornerShape(50),
        color = MaterialTheme.colorScheme.surfaceVariant,
        shadowElevation = 1.dp,
        tonalElevation = 0.dp
    ) {
        Box(Modifier.size(40.dp), contentAlignment = androidx.compose.ui.Alignment.Center) {
            Icon(icon, contentDescription = description,
                tint = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}
