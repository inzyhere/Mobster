package com.inzyhere.universalvideoextractor

import android.content.Context
import android.graphics.Bitmap
import android.util.Size
import android.widget.Toast
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.documentfile.provider.DocumentFile
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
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
import coil.compose.AsyncImage

internal data class SavedMediaItem(
    val uri: Uri,
    val name: String,
    val thumbnail: Bitmap?,
    val mimeType: String?
)

private data class DownloadUiSnapshot(
    val account: String? = null,
    val jobs: List<WorkInfo> = emptyList(),
    val pausedIds: Set<java.util.UUID> = emptySet()
)

@OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class, ExperimentalMaterial3Api::class)
@Composable
fun DownloadsScreen(onBack: (() -> Unit)? = null) {
    val context = LocalContext.current
    val workManager = remember { WorkManager.getInstance(context) }
    val torrentDownloads by MobsterTorrentEngine.downloads.collectAsState()
    val hasSavedTorrentTasks by MobsterTorrentEngine.hasSavedTasks.collectAsState()
    var showAddTorrent by remember { mutableStateOf(false) }
    var selectedDownloadsTab by rememberSaveable { mutableStateOf("All") }
    var magnetDraft by remember { mutableStateOf("") }
    var sequentialTorrent by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    var refresh by remember { mutableIntStateOf(0) }
    var exportingGroupId by remember { mutableStateOf<String?>(null) }
    var pendingManifest by remember { mutableStateOf<String?>(null) }
    val exportManifestFile = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        val manifest = pendingManifest
        pendingManifest = null
        exportingGroupId = null
        if (uri != null && manifest != null) scope.launch {
            val written = withContext(Dispatchers.IO) {
                runCatching {
                    context.contentResolver.openOutputStream(uri, "wt")?.use {
                        it.write(manifest.toByteArray(Charsets.UTF_8))
                    } != null
                }.getOrDefault(false)
            }
            Toast.makeText(context, if (written) "Playlist manifest saved" else "Could not save playlist manifest.", Toast.LENGTH_LONG).show()
        }
    }
    var pendingImport by remember { mutableStateOf<String?>(null) }
    var importingPlaylist by remember { mutableStateOf(false) }
    val importMediaFolder = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { folderUri ->
        val manifest = pendingImport
        pendingImport = null
        if (folderUri == null || manifest == null) importingPlaylist = false
        else scope.launch {
            val result = withContext(Dispatchers.IO) {
                runCatching {
                    context.contentResolver.takePersistableUriPermission(folderUri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    MobsterOfflinePlaylistIndex.importManifest(context, manifest, folderUri)
                }
            }
            importingPlaylist = false
            result.onSuccess {
                refresh++
                Toast.makeText(context, "${it.restored} entries restored · ${it.unavailable} unavailable.", Toast.LENGTH_LONG).show()
            }.onFailure {
                Toast.makeText(context, it.message ?: "Could not restore playlist.", Toast.LENGTH_LONG).show()
            }
        }
    }
    val importManifestFile = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) scope.launch {
            importingPlaylist = true
            val result = withContext(Dispatchers.IO) {
                runCatching { MobsterOfflinePlaylistIndex.readManifest(context, uri) }
            }
            result.onSuccess { manifest ->
                pendingImport = manifest
                Toast.makeText(context, "Choose the folder containing the downloaded videos.", Toast.LENGTH_LONG).show()
                importMediaFolder.launch(null)
            }.onFailure {
                importingPlaylist = false
                Toast.makeText(context, it.message ?: "Could not read playlist manifest.", Toast.LENGTH_LONG).show()
            }
        }
    }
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
    val accountId = MobsterSession.accountId.collectAsState().value
    val controlRevision by DownloadTaskManager.controlRevision.collectAsState()
    val snapshot by produceState(DownloadUiSnapshot(), workManager, accountId, controlRevision) {
        while (true) {
            value = withContext(Dispatchers.IO) {
                val eligible = workManager.getWorkInfosByTag(DownloadWorker.TAG).get()
                    .filter { DownloadTaskManager.visibleToAccount(context, it, accountId) }
                DownloadUiSnapshot(accountId, eligible,
                    eligible.filter { DownloadTaskManager.isPaused(context, it) }.map { it.id }.toSet())
            }
            delay(1500)
        }
    }
    // produceState retains its previous value while refreshing; never display
    // a different account's private-native transfer metadata during that gap.
    val jobs = snapshot.jobs.takeIf { snapshot.account == accountId }.orEmpty()
    val pausedIds = snapshot.pausedIds.takeIf { snapshot.account == accountId }.orEmpty()
    var hiddenIds by remember {
        mutableStateOf(
            context.getSharedPreferences("mobster_download_history", Context.MODE_PRIVATE)
                .getStringSet("hidden_work_ids", emptySet()).orEmpty().toSet()
        )
    }
    val visibleJobs = jobs.filterNot { hiddenIds.contains(it.id.toString()) || DownloadTaskManager.isHidden(context, it.id) }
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
    // Keep playlist ordering independent of MediaStore DATE_ADDED and WorkManager completion order.
    val completedIds = jobs.filter {
        it.state == WorkInfo.State.SUCCEEDED && it.outputData.getString("status") == "completed"
    }.map { it.id }
    val offlineLibrary by produceState(initialValue = Pair(emptyList<SavedMediaItem>(), emptyList<MobsterOfflinePlaylistIndex.Group>()),
        refresh, completedIds) {
        value = withContext(Dispatchers.IO) {
            MobsterOfflinePlaylistIndex.recoverCompleted(context, jobs)
            val groups = MobsterOfflinePlaylistIndex.groups(context)
            val listed = loadMobsterSavedMedia(context)
            val listedKeys = listed.map { MobsterOfflinePlaylistIndex.mediaKey(it.uri) }.toSet()
            val explicit = groups.flatMap { it.entries }.mapNotNull { entry ->
                val uri = entry.uri ?: return@mapNotNull null
                if (MobsterOfflinePlaylistIndex.mediaKey(uri) in listedKeys ||
                    !MobsterOfflinePlaylistIndex.readableVideo(context, uri)) return@mapNotNull null
                SavedMediaItem(uri, entry.title, null, runCatching { context.contentResolver.getType(uri) }.getOrNull())
            }.distinctBy { MobsterOfflinePlaylistIndex.mediaKey(it.uri) }
            Pair(listed + explicit, groups)
        }
    }
    val items = offlineLibrary.first
    val playlistGroups = offlineLibrary.second
    val filesByKey = items.associateBy { MobsterOfflinePlaylistIndex.mediaKey(it.uri) }
    val claimedKeys = playlistGroups.flatMap { group -> group.entries.mapNotNull { it.uri } }
        .map(MobsterOfflinePlaylistIndex::mediaKey).toSet()
    val standaloneFiles = items.filterNot { MobsterOfflinePlaylistIndex.mediaKey(it.uri) in claimedKeys }
    val activeCount = visibleJobs.count {
        it.id !in pausedIds && it.state == WorkInfo.State.RUNNING &&
            it.progress.getString("status") != "Waiting for a download slot"
    }
    val queuedCount = visibleJobs.count {
        it.id !in pausedIds && (it.state == WorkInfo.State.ENQUEUED ||
            it.state == WorkInfo.State.BLOCKED ||
            (it.state == WorkInfo.State.RUNNING && it.progress.getString("status") == "Waiting for a download slot"))
    }
    val completedJobs = visibleJobs.filter {
        it.state == WorkInfo.State.SUCCEEDED && it.outputData.getString("status") == "completed"
    }
    val downloadingJobs = visibleJobs.filter {
        it.state == WorkInfo.State.RUNNING || it.state == WorkInfo.State.ENQUEUED ||
            it.state == WorkInfo.State.BLOCKED ||
            it.id in pausedIds
    }
    val jobsForTab = when (selectedDownloadsTab) {
        "Downloading" -> downloadingJobs
        "Completed" -> completedJobs
        else -> visibleJobs
    }
    Column(Modifier.fillMaxSize().padding(horizontal = MobsterSpacing.md)) {
        Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            onBack?.let { MobsterBackAction(it) }
            Text("Downloads", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge,
                fontWeight = androidx.compose.ui.text.font.FontWeight.SemiBold)
            var downloadsMenu by remember { mutableStateOf(false) }
            Box {
                IconButton(onClick = { downloadsMenu = true }) { Icon(Icons.Outlined.MoreVert, "Download options") }
                DropdownMenu(expanded = downloadsMenu, onDismissRequest = { downloadsMenu = false }) {
                    DropdownMenuItem(text = { Text("Add torrent") }, onClick = { downloadsMenu = false; showAddTorrent = true })
                    DropdownMenuItem(text = { Text(if (importingPlaylist) "Restoring playlist…" else "Import playlist manifest") },
                        enabled = !importingPlaylist, onClick = {
                            downloadsMenu = false
                            importManifestFile.launch(arrayOf("application/json", "text/plain", "application/octet-stream"))
                        })
                }
            }
        }
        Column(Modifier.fillMaxWidth().weight(1f).verticalScroll(rememberScrollState())
            .padding(bottom = MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
        if (activeCount + queuedCount > 0) Text("${activeCount} active · ${queuedCount} queued",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Row(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)
        ) {
            listOf("All", "Downloading", "Completed").forEach { tab ->
                FilterChip(
                    selected = selectedDownloadsTab == tab,
                    onClick = { selectedDownloadsTab = tab },
                    label = { Text(tab) }
                )
            }
        }

        if (selectedDownloadsTab != "Completed") {
        if (wifiOnlyEnabled && !isWifi && (queuedCount > 0 || torrentDownloads.isNotEmpty())) {
            Surface(
                Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(MobsterCorners.control),
                color = MaterialTheme.colorScheme.secondaryContainer
            ) {
                Text(
                    "Waiting for Wi-Fi",
                    Modifier.padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.sm),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSecondaryContainer
                )
            }
        }

        if (torrentDownloads.isEmpty() && hasSavedTorrentTasks) {
            TextButton(onClick = { MobsterTorrentEngine.resumeAll(context) }) {
                Text("Resume saved torrent transfers")
            }
        }

        if (torrentDownloads.isNotEmpty()) {
            MobsterSectionHeading("Downloading")
        }

        torrentDownloads.forEach { torrent ->
            var menuExpanded by remember(torrent.id) { mutableStateOf(false) }
            Surface(
                Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(MobsterCorners.card),
                color = MaterialTheme.colorScheme.background
            ) {
                Column(
                    Modifier.fillMaxWidth().padding(vertical = MobsterSpacing.xs),
                    verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)
                ) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(torrent.name, style = MaterialTheme.typography.titleSmall, maxLines = 2)
                            Text(
                                when {
                                    torrent.seeding -> "Seeding"
                                    torrent.paused -> "Paused"
                                    else -> "Downloading · ↓ ${formatTorrentRate(torrent.downloadBytesPerSecond)}"
                                },
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                        IconButton(onClick = { menuExpanded = true }) { Icon(Icons.Outlined.MoreVert, "More options", tint = MaterialTheme.colorScheme.onBackground) }
                        DropdownMenu(expanded = menuExpanded, onDismissRequest = { menuExpanded = false }) {
                            DropdownMenuItem(
                                text = { Text(if (torrent.paused) "Resume" else "Pause") },
                                onClick = {
                                    menuExpanded = false
                                    if (torrent.paused) MobsterTorrentEngine.resume(context, torrent.id)
                                    else MobsterTorrentEngine.pause(torrent.id)
                                }
                            )
                            DropdownMenuItem(
                                text = { Text("Remove transfer") },
                                onClick = { menuExpanded = false; MobsterTorrentEngine.remove(torrent.id) }
                            )
                        }
                    }
                    LinearProgressIndicator(progress = { torrent.progress }, modifier = Modifier.fillMaxWidth())
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("${(torrent.progress * 100).toInt()}%",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Text("${formatTorrentBytes(torrent.downloadedBytes)} / ${formatTorrentBytes(torrent.totalBytes)}",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }

        if (selectedDownloadsTab == "Downloading" && torrentDownloads.isEmpty() && jobsForTab.isEmpty()) {
            Text("No downloads in progress.", color = MaterialTheme.colorScheme.onSurfaceVariant)
        }

        }
    if (jobsForTab.isNotEmpty()) {
        Text(
            when (selectedDownloadsTab) {
                "Downloading" -> "Downloading"
                "Completed" -> "Completed"
                else -> "Download activity"
            },
            style = MaterialTheme.typography.titleSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
    }
        jobsForTab.sortedByDescending { it.runAttemptCount }.forEach { work ->
            val jobData = DownloadTaskManager.dataFor(work, context)
            val name = jobData.getString(DownloadWorker.KEY_TITLE) ?: "Mobster download"
            val scheduledAt = jobData.getLong(DownloadWorker.KEY_SCHEDULED_AT, 0L)
            val scheduledLabel = if (scheduledAt > System.currentTimeMillis()) {
                java.text.DateFormat.getDateTimeInstance().format(java.util.Date(scheduledAt))
            } else null
            val paused = work.id in pausedIds
            val percent = when {
                paused || work.state == WorkInfo.State.FAILED || work.state == WorkInfo.State.SUCCEEDED ->
                    work.outputData.getInt("percent", work.progress.getInt("percent", 0))
                else -> work.progress.getInt("percent", 0)
            }.coerceIn(0, 100)
            val failed = work.state == WorkInfo.State.FAILED
            val running = !paused && (work.state == WorkInfo.State.RUNNING || work.state == WorkInfo.State.ENQUEUED || work.state == WorkInfo.State.BLOCKED)
            val terminal = work.state == WorkInfo.State.SUCCEEDED ||
                work.state == WorkInfo.State.FAILED || work.state == WorkInfo.State.CANCELLED
            val status = when {
                paused -> "Paused"
                failed -> "Couldn't finish"
                work.state == WorkInfo.State.SUCCEEDED && work.outputData.getString("status") == "cancelled" -> "Cancelled"
                work.state == WorkInfo.State.SUCCEEDED -> "Completed"
                work.state == WorkInfo.State.CANCELLED -> "Cancelled"
                scheduledLabel != null -> "Scheduled · ${scheduledLabel}"
                work.state == WorkInfo.State.ENQUEUED && wifiOnlyEnabled && !isWifi -> "Waiting for Wi-Fi"
                work.state == WorkInfo.State.ENQUEUED && !hasValidatedInternet -> "Waiting for connection"
                work.state == WorkInfo.State.ENQUEUED -> "Queued"
                else -> work.progress.getString("status") ?: "Downloading"
            }
            var menuExpanded by remember(work.id) { mutableStateOf(false) }
            Surface(
                Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(MobsterCorners.card),
                color = MaterialTheme.colorScheme.background
            ) {
                Column(
                    Modifier.fillMaxWidth().padding(vertical = MobsterSpacing.xs),
                    verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)
                ) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(name, style = MaterialTheme.typography.titleSmall, maxLines = 2)
                            Text(status, style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1)
                        }
                        IconButton(onClick = { menuExpanded = true }) { Icon(Icons.Outlined.MoreVert, "More options", tint = MaterialTheme.colorScheme.onBackground) }
                        DropdownMenu(expanded = menuExpanded, onDismissRequest = { menuExpanded = false }) {
                            if (running || (paused && !work.state.isFinished)) {
                                DropdownMenuItem(text = { Text("Cancel") }, onClick = {
                                    menuExpanded = false
                                    DownloadTaskManager.cancel(context, work)
                                })
                            }
                            if (paused && work.state.isFinished) {
                                DropdownMenuItem(text = { Text("Cancel and delete partial files") }, onClick = {
                                    menuExpanded = false
                                    DownloadTaskManager.discardPaused(context, work)
                                    hiddenIds = hiddenIds + work.id.toString()
                                })
                            }
                            if (paused || failed || work.state == WorkInfo.State.CANCELLED) {
                                DropdownMenuItem(text = { Text(if (paused) "Resume" else "Retry") }, onClick = {
                                    menuExpanded = false
                                    DownloadTaskManager.resume(context, work)
                                })
                            }
                            if (!paused && work.state == WorkInfo.State.ENQUEUED) {
                                DropdownMenuItem(text = { Text("Restart") }, onClick = {
                                    menuExpanded = false
                                    DownloadTaskManager.restartQueued(context, work)
                                })
                            }
                            if (terminal) {
                                DropdownMenuItem(text = { Text("Remove from list") }, onClick = {
                                    menuExpanded = false
                                    DownloadTaskManager.hideFromHistory(context, work.id)
                                    hiddenIds = hiddenIds + work.id.toString()
                                })
                            }
                        }
                    }
                    if (!paused && (work.state == WorkInfo.State.ENQUEUED || work.state == WorkInfo.State.BLOCKED ||
                        (work.state == WorkInfo.State.RUNNING && percent == 0))) {
                        LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                    } else {
                        LinearProgressIndicator(progress = { percent / 100f }, modifier = Modifier.fillMaxWidth())
                    }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text(
                            when {
                                work.state == WorkInfo.State.SUCCEEDED && work.outputData.getString("status") == "completed" -> "Complete"
                                work.outputData.getString("status") == "cancelled" -> "Cancelled"
                                paused -> "${percent}% · Paused"
                                failed -> "${percent}% · Failed"
                                else -> "${percent}%"
                            },
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        if (running) {
                            TextButton(onClick = { DownloadTaskManager.pause(context, work) }) { Text("Pause") }
                        } else if (paused) {
                            TextButton(onClick = { DownloadTaskManager.resume(context, work) }) { Text("Resume") }
                        }
                    }
                }
            }
        }

        if (selectedDownloadsTab != "Downloading") {
        Row(
            Modifier.fillMaxWidth(),
            verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Text("Completed files", style = MaterialTheme.typography.titleSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            TextButton(onClick = { refresh++ }) { Text("Refresh") }
        }
        if (playlistGroups.isNotEmpty()) {
            MobsterSectionHeading("Offline playlists")
            playlistGroups.forEach { group ->
                var expanded by remember(group.id) { mutableStateOf(false) }
                val available = group.entries.mapNotNull { entry ->
                    entry.position.takeIf { entry.uri?.let { uri ->
                        filesByKey[MobsterOfflinePlaylistIndex.mediaKey(uri)]?.mimeType?.let { mime ->
                            mime.startsWith("video/", true) || mime == "application/x-matroska"
                        } == true
                    } == true }
                }.toSet()
                val downloaded = available.size
                fun openOccurrence(entry: MobsterOfflinePlaylistIndex.Entry) {
                    val file = entry.uri?.let { filesByKey[MobsterOfflinePlaylistIndex.mediaKey(it)] } ?: return
                    val intent = Intent(VideoRequest.ACTION)
                        .putExtra(VideoRequest.EXTRA_PLAYER_URL, file.uri.toString())
                        .putExtra(VideoRequest.EXTRA_PLAYER_TITLE, entry.title)
                        .putExtra(VideoRequest.EXTRA_PLAYER_SURFACE, "downloads")
                        .putExtra(VideoRequest.EXTRA_RETURN_TO_PLAYLIST, true)
                        .putExtra(VideoRequest.EXTRA_OFFLINE_PLAYLIST_ID, group.id)
                        .putExtra(VideoRequest.EXTRA_OFFLINE_PLAYLIST_POSITION, entry.position)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    runCatching { launchMobsterAudioOrActivity(context, intent) }
                        .onFailure { Toast.makeText(context, "Can't open this downloaded file.", Toast.LENGTH_SHORT).show() }
                }
                Row(Modifier.fillMaxWidth(), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(group.title, style = MaterialTheme.typography.titleMedium, maxLines = 2)
                        Text("$downloaded of ${group.expectedCount} saved", style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    TextButton(enabled = available.isNotEmpty(), onClick = {
                        MobsterOfflinePlaylistIndex.resumeEntry(context, group, available)?.let(::openOccurrence)
                    }) { Text("Play / resume") }
                    TextButton(onClick = { expanded = !expanded }) { Text(if (expanded) "Hide" else "Open") }
                }
                if (expanded) {
                    TextButton(enabled = available.isNotEmpty() && exportingGroupId == null, onClick = {
                        exportingGroupId = group.id
                        scope.launch {
                            val result = withContext(Dispatchers.IO) {
                                runCatching { MobsterOfflinePlaylistIndex.exportManifest(context, group.id) }
                            }
                            result.onSuccess { manifest ->
                                pendingManifest = manifest
                                exportManifestFile.launch("mobster-playlist-${group.id.take(8)}.json")
                            }.onFailure {
                                exportingGroupId = null
                                Toast.makeText(context, it.message ?: "Couldn't export playlist.", Toast.LENGTH_LONG).show()
                            }
                        }
                    }) { Text(if (exportingGroupId == group.id) "Verifying files…" else "Export playlist manifest") }
                    group.entries.forEach { entry ->
                        var menu by remember(group.id, entry.position) { mutableStateOf(false) }
                        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        TextButton(enabled = entry.position in available, modifier = Modifier.weight(1f), onClick = { openOccurrence(entry) }) {
                            Text("${entry.position}. ${entry.title}" + if (entry.position !in available) " · Not available offline" else "")
                        }
                        if (entry.uri != null) Box {
                            IconButton(onClick = { menu = true }) { Icon(Icons.Outlined.MoreVert, "More options") }
                            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                                DropdownMenuItem(text = { Text("Remove from playlist (keep file)") }, onClick = {
                                    menu = false
                                    scope.launch {
                                        val removed = withContext(Dispatchers.IO) {
                                            runCatching { MobsterOfflinePlaylistIndex.remove(context, group.id, entry.position, entry.uri) }
                                                .getOrDefault(false)
                                        }
                                        if (removed) refresh++
                                        else Toast.makeText(context, "Couldn't remove this playlist entry.", Toast.LENGTH_SHORT).show()
                                    }
                                })
                            }
                        }
                        }
                    }
                }
            }
            MobsterSectionHeading("Standalone downloads")
        }
        if (standaloneFiles.isEmpty()) {
            if (playlistGroups.isEmpty()) MbIllustration(MbScene.DOWNLOADS, modifier = Modifier.width(160.dp).align(androidx.compose.ui.Alignment.CenterHorizontally))
            Text(if (playlistGroups.isNotEmpty()) "No standalone downloads." else "Completed downloads will appear here.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        } else {
            Column(
                modifier = Modifier.fillMaxWidth(),
                verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)
            ) {
                standaloneFiles.forEach { item ->
                    var menuExpanded by remember(item.uri) { mutableStateOf(false) }
                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        color = MaterialTheme.colorScheme.background
                    ) {
                        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                            Box(Modifier.width(112.dp)) {
                                Surface(
                                    onClick = {
                                        val isVideo = item.mimeType?.startsWith("video/", true) == true
                                        val intent = if (isMobsterAudio(item)) {
                                            mobsterLocalAudioIntent(context, item)
                                        } else if (isVideo) {
                                            Intent(VideoRequest.ACTION).apply {
                                                putExtra(VideoRequest.EXTRA_PLAYER_URL, item.uri.toString())
                                                putExtra(VideoRequest.EXTRA_PLAYER_TITLE, item.name)
                                                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                            }
                                        } else {
                                            Intent(Intent.ACTION_VIEW).apply {
                                                setDataAndType(item.uri, item.mimeType ?: context.contentResolver.getType(item.uri) ?: "*/*")
                                                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                            }
                                        }
                                        runCatching { launchMobsterAudioOrActivity(context, intent) }
                                            .onFailure { Toast.makeText(context, "Can't open this downloaded file.", Toast.LENGTH_SHORT).show() }
                                    },
                                    modifier = Modifier.fillMaxWidth(),
                                    color = MaterialTheme.colorScheme.surfaceVariant,
                                    shape = RoundedCornerShape(MobsterCorners.control)
                                ) {
                                    if (item.thumbnail != null) {
                                        AsyncImage(
                                            model = item.thumbnail,
                                            contentDescription = item.name,
                                            modifier = Modifier.fillMaxWidth().aspectRatio(16f / 9f),
                                            contentScale = androidx.compose.ui.layout.ContentScale.Crop
                                        )
                                    } else {
                                        Box(
                                            Modifier.fillMaxWidth().aspectRatio(16f / 9f)
                                                .background(MaterialTheme.colorScheme.surfaceVariant),
                                            contentAlignment = androidx.compose.ui.Alignment.Center
                                        ) {
                                            Icon(if (item.mimeType?.startsWith("audio/", true) == true) Icons.Outlined.MusicNote else Icons.Outlined.PlayArrow,
                                                contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
                                        }
                                    }
                                }
                                Box(Modifier.align(androidx.compose.ui.Alignment.TopEnd).padding(4.dp)) {
                                    TextButton(onClick = { menuExpanded = true }) { Icon(Icons.Outlined.MoreVert, "More options", tint = MaterialTheme.colorScheme.onBackground) }
                                    DropdownMenu(
                                        expanded = menuExpanded,
                                        onDismissRequest = { menuExpanded = false }
                                    ) {
                                        DropdownMenuItem(
                                            text = { Text("Play") },
                                            onClick = {
                                                menuExpanded = false
                                                val isVideo = item.mimeType?.startsWith("video/", true) == true
                                                val intent = if (isMobsterAudio(item)) {
                                                    mobsterLocalAudioIntent(context, item)
                                                } else if (isVideo) {
                                                    Intent(VideoRequest.ACTION).apply {
                                                        putExtra(VideoRequest.EXTRA_PLAYER_URL, item.uri.toString())
                                                        putExtra(VideoRequest.EXTRA_PLAYER_TITLE, item.name)
                                                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                                    }
                                                } else {
                                                    Intent(Intent.ACTION_VIEW).apply {
                                                        setDataAndType(item.uri, item.mimeType ?: context.contentResolver.getType(item.uri) ?: "*/*")
                                                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                                    }
                                                }
                                                runCatching { launchMobsterAudioOrActivity(context, intent) }
                                                    .onFailure { Toast.makeText(context, "Can't open this downloaded file.", Toast.LENGTH_SHORT).show() }
                                            }
                                        )
                                        DropdownMenuItem(
                                            text = { Text("Delete") },
                                            onClick = {
                                                menuExpanded = false
                                                val removed = runCatching {
                                                    context.contentResolver.delete(item.uri, null, null) > 0
                                                }.getOrDefault(false) || runCatching {
                                                    DocumentFile.fromSingleUri(context, item.uri)?.delete() == true
                                                }.getOrDefault(false)
                                                if (removed) {
                                                    refresh++
                                                    Toast.makeText(context, "Deleted", Toast.LENGTH_SHORT).show()
                                                } else {
                                                    Toast.makeText(context, "Couldn't delete this file.", Toast.LENGTH_SHORT).show()
                                                }
                                            }
                                        )
                                    }
                                }
                            }
                            Text(
                                item.name,
                                Modifier.weight(1f),
                                style = MaterialTheme.typography.bodyMedium,
                                maxLines = 2,
                                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis
                            )
                        }
                    }
                }
            }
        }
        }
    }
    }

    if (showAddTorrent) {
        ModalBottomSheet(onDismissRequest = { showAddTorrent = false },
            containerColor = MaterialTheme.colorScheme.background.copy(alpha = .98f),
            contentColor = MaterialTheme.colorScheme.onBackground,
            shape = RoundedCornerShape(topStart = 22.dp, topEnd = 22.dp)) {
                Column(Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md).imePadding().verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                    Text("Add torrent", style = MaterialTheme.typography.titleLarge)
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
                        Text("Download in order for preview")
                    }
                    TextButton(
                        onClick = { torrentFilePicker.launch(arrayOf("*/*")) },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("Choose torrent file") }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End,
                        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    TextButton(onClick = { showAddTorrent = false }) { Text("Cancel") }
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
                ) { Text("Add torrent") }
                    }
                    Spacer(Modifier.height(MobsterSpacing.sm))
                }
        }
    }
}


@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(
    themeMode: String,
    onThemeModeChange: (String) -> Unit,
    onBack: () -> Unit,
    onOpenAbout: () -> Unit = {}
) {
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("vidzap_settings", 0) }
    val accountScope = rememberCoroutineScope()
    val lifecycleOwner = LocalLifecycleOwner.current
    var notificationsEnabled by remember { mutableStateOf(MobsterPermissionPolicy.hasNotifications(context)) }
    var quality by remember { mutableStateOf(prefs.getString("default_quality", "Best available") ?: "Best available") }
    var location by remember { mutableStateOf(prefs.getString("download_location", "Downloads/Mobster") ?: "Downloads/Mobster") }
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
        val canNotify = granted && MobsterPermissionPolicy.hasNotifications(context)
        notificationsEnabled = MobsterPermissionPolicy.hasNotifications(context)
        downloadRecommendations = canNotify
        prefs.edit().putBoolean(DownloadRecommendationWorker.KEY_ENABLED, canNotify).apply()
        if (canNotify) DownloadRecommendationWorker.scheduleCheck(context)
        Toast.makeText(
            context,
            if (canNotify) "Smart download suggestions enabled" else "Allow Mobster notifications to receive download suggestions",
            Toast.LENGTH_SHORT
        ).show()
    }
    val appNotificationPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) {
        notificationsEnabled = MobsterPermissionPolicy.hasNotifications(context)
        downloadRecommendations = notificationsEnabled && prefs.getBoolean(DownloadRecommendationWorker.KEY_ENABLED, true)
    }
    fun updateDownloadRecommendations(enabled: Boolean) {
        if (!enabled) {
            downloadRecommendations = false
            prefs.edit().putBoolean(DownloadRecommendationWorker.KEY_ENABLED, false).apply()
        } else if (MobsterPermissionPolicy.notificationRequiresRuntimePrompt(context)) {
            MobsterPermissionPolicy.recordNotificationPrompt(context)
            downloadRecommendationPermissionLauncher.launch(android.Manifest.permission.POST_NOTIFICATIONS)
        } else if (!MobsterPermissionPolicy.hasNotifications(context)) {
            MobsterPermissionPolicy.openSettings(context, MobsterPermissionPolicy.notificationSettings(context))
        } else {
            downloadRecommendations = true
            prefs.edit().putBoolean(DownloadRecommendationWorker.KEY_ENABLED, true).apply()
            DownloadRecommendationWorker.scheduleCheck(context)
        }
    }
    fun updateWifiOnlyDownloads(enabled: Boolean) {
        wifiOnlyDownloads = enabled
        prefs.edit().putBoolean("downloads_wifi_only", enabled).apply()
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            MobsterTorrentTransferJobService.refreshNetworkRequirement(context)
        }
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
            MobsterPermissionPolicy.automaticDetectionEnabled(
                MobsterPermissionPolicy.hasAccessibility(context),
                prefs.getBoolean("accessibility_disclosure_accepted", false),
                prefs.getBoolean("auto_detect", false)
            )
        )
    }
    var showAccessibilityDisclosure by remember { mutableStateOf(false) }
    var qualityOpen by remember { mutableStateOf(false) }
    val customTree = remember { prefs.getString("download_tree_uri", null) }
    var customFolderName by remember { mutableStateOf(customTree?.let {
        DocumentFile.fromTreeUri(context, Uri.parse(it))?.name
    } ?: "") }
    var accessibilityEnabled by remember { mutableStateOf(MobsterPermissionPolicy.hasAccessibility(context)) }
    var mediaSessionAccessEnabled by remember { mutableStateOf(MobsterPermissionPolicy.hasMediaSessionAccess(context)) }
    fun updatePermissionState() {
        accessibilityEnabled = MobsterPermissionPolicy.hasAccessibility(context)
        mediaSessionAccessEnabled = MobsterPermissionPolicy.hasMediaSessionAccess(context)
        notificationsEnabled = MobsterPermissionPolicy.hasNotifications(context)
        autoDetect = MobsterPermissionPolicy.automaticDetectionEnabled(
            accessibilityEnabled, prefs.getBoolean("accessibility_disclosure_accepted", false),
            prefs.getBoolean("auto_detect", false)
        )
        if (!autoDetect) prefs.edit().putBoolean("auto_detect", false).apply()
        downloadRecommendations = notificationsEnabled && prefs.getBoolean(DownloadRecommendationWorker.KEY_ENABLED, true)
    }
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) updatePermissionState()
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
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
    // A system Settings screen does not return a permission result; re-read real access.
    // Only an explicit request to turn detection on may change the local preference.
    var enableDetectionOnReturn by rememberSaveable { mutableStateOf(false) }
    val accessibilitySettingsLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) {
        accessibilityEnabled = MobsterPermissionPolicy.hasAccessibility(context)
        if (enableDetectionOnReturn) {
            prefs.edit().putBoolean("auto_detect", MobsterPermissionPolicy.allowAfterSettings(
                accessibilityEnabled, prefs.getBoolean("accessibility_disclosure_accepted", false), true
            )).apply()
        }
        enableDetectionOnReturn = false
        updatePermissionState()
    }
    fun openAccessibilitySettings(enableOnReturn: Boolean) {
        enableDetectionOnReturn = enableOnReturn
        val launched = MobsterPermissionPolicy.openSettings(context, Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) {
            accessibilitySettingsLauncher.launch(it)
        }
        if (!launched) enableDetectionOnReturn = false
    }
    val requestAccessibilitySetup = {
        if (prefs.getBoolean("accessibility_disclosure_accepted", false)) {
            if (accessibilityEnabled) {
                autoDetect = true
                prefs.edit().putBoolean("auto_detect", true).apply()
            } else {
                autoDetect = false
                prefs.edit().putBoolean("auto_detect", false).apply()
                openAccessibilitySettings(true)
            }
        } else {
            showAccessibilityDisclosure = true
        }
    }
    val mediaSessionSettingsLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { updatePermissionState() }
    val qualities = listOf("Best available", "1080p", "720p", "480p", "360p", "Audio only")
    Column(
        Modifier.fillMaxSize().padding(horizontal = MobsterSpacing.md)
    ) {
        Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            MobsterBackAction(onBack)
            Text("Settings", style = MaterialTheme.typography.titleLarge, fontWeight = androidx.compose.ui.text.font.FontWeight.SemiBold)
        }
        Column(Modifier.fillMaxWidth().weight(1f).verticalScroll(rememberScrollState()).padding(bottom = MobsterSpacing.md),
            verticalArrangement = Arrangement.spacedBy(MobsterSpacing.md)) {

        SettingsGroup("APPEARANCE") {
            Column(verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)
                ) {
                    listOf("system" to "System", "light" to "Light", "dark" to "Dark").forEach { (value, label) ->
                        FilterChip(
                            modifier = Modifier.heightIn(min = MobsterTouchTarget.minimum),
                            selected = themeMode == value,
                            onClick = { onThemeModeChange(value) },
                            border = null,
                            colors = FilterChipDefaults.filterChipColors(
                                containerColor = MaterialTheme.colorScheme.surfaceVariant,
                                selectedContainerColor = MaterialTheme.colorScheme.primary.copy(alpha = .14f),
                                selectedLabelColor = MaterialTheme.colorScheme.primary),
                            label = { Text(label, maxLines = 1,
                                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis) }
                        )
                    }
                }
            }
        }

        SettingsGroup("NOTIFICATIONS") {
            SettingsPreferenceRow(
                "Smart download suggestions",
                "Based on your viewing and saved videos",
                trailing = {
                    Switch(checked = downloadRecommendations, onCheckedChange = ::updateDownloadRecommendations)
                },
                onClick = { updateDownloadRecommendations(!downloadRecommendations) }
            )
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.55f))
            SettingsPreferenceRow(
                "App notifications",
                summary = if (notificationsEnabled) "Enabled · Manage in Android Settings" else "Disabled · Allow notifications"
            ) {
                if (MobsterPermissionPolicy.notificationRequiresRuntimePrompt(context)) {
                    MobsterPermissionPolicy.recordNotificationPrompt(context)
                    appNotificationPermissionLauncher.launch(android.Manifest.permission.POST_NOTIFICATIONS)
                } else {
                    MobsterPermissionPolicy.openSettings(context, MobsterPermissionPolicy.notificationSettings(context))
                }
            }
        }

        SettingsGroup("PLAYBACK & DATA") {
            SettingsPreferenceRow(
                "Media session access",
                if (mediaSessionAccessEnabled) "Enabled · Reads media metadata from other apps" else "Optional · Android may restrict this access for downloaded apps",
                trailing = { Text("Manage", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary) },
                onClick = {
                    MobsterPermissionPolicy.openMediaSessionSettings(context) {
                        mediaSessionSettingsLauncher.launch(it)
                    }
                }
            )
        }

        SettingsGroup("DOWNLOADS & STORAGE") {
            SettingsPreferenceRow(
                "Download on Wi-Fi only",
                if (wifiOnlyDownloads) null else "Mobile data may be used",
                trailing = {
                    Switch(checked = wifiOnlyDownloads, onCheckedChange = ::updateWifiOnlyDownloads)
                },
                onClick = { updateWifiOnlyDownloads(!wifiOnlyDownloads) }
            )
            Box(Modifier.fillMaxWidth()) {
                SettingsPreferenceRow("Default quality", summary = quality, onClick = { qualityOpen = true })
                DropdownMenu(expanded = qualityOpen, onDismissRequest = { qualityOpen = false }) {
                    qualities.forEach { item ->
                        DropdownMenuItem(text = { Text(item) }, onClick = {
                            quality = item
                            prefs.edit().putString("default_quality", item).apply()
                            qualityOpen = false
                        })
                    }
                }
            }
            SettingsPreferenceRow("Storage path",
                summary = if (customFolderName.isNotBlank()) customFolderName else location,
                onClick = { folderPicker.launch(null) })
            if (customFolderName.isNotBlank()) TextButton(onClick = {
                prefs.edit().remove("download_tree_uri").putString("download_location", "Downloads/Mobster").apply()
                customFolderName = ""
                location = "Downloads/Mobster"
            }) { Text("Reset storage path") }
        }

        SettingsGroup("ACCESSIBILITY & AUTOMATIC DETECTION") {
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
            SettingsPreferenceRow(
                if (accessibilityEnabled) "Review accessibility access" else "Review optional accessibility access",
                if (accessibilityEnabled) "Android Settings" else MobsterPermissionPolicy.restrictedAccessNote(android.os.Build.VERSION.SDK_INT),
                onClick = {
                    if (accessibilityEnabled) openAccessibilitySettings(false) else requestAccessibilitySetup()
                }
            )
            Text(MobsterPermissionPolicy.SHARE_FALLBACK,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(horizontal = MobsterSpacing.sm))
        }

        val recommendationOwner by MobsterSession.accountId.collectAsState()
        recommendationOwner?.let { owner ->
            SettingsGroup("PRIVACY") {
                // Privacy deletion and prior account choices remain available;
                // these are not recommendation setup requirements.
                SettingsPreferenceRow("Clear recommendation cache") {
                    accountScope.launch {
                        try {
                            val state = MobsterEngagementSync.read(owner)
                            if (state.revision > 0 || state.enabled) MobsterEngagementSync.action(owner, "clear")
                            kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                                MobsterNativeEngagement.clearLocalSignals(owner)
                            }
                            Toast.makeText(context, "Recommendation cache cleared. Library history is managed separately.", Toast.LENGTH_SHORT).show()
                        } catch (cancelled: kotlinx.coroutines.CancellationException) { throw cancelled }
                        catch (_: Exception) {
                            Toast.makeText(context, "Could not clear recommendation data.", Toast.LENGTH_SHORT).show()
                        }
                    }
                }
            }
        }

        SettingsGroup("HELP & SUPPORT") {
            SettingsPreferenceRow(
                "About Mobster"
            ) { onOpenAbout() }
        }
    }
    }
    // Preserve the actual permission disclosure rather than decorative copy.
    if (showAccessibilityDisclosure) {
        AlertDialog(onDismissRequest = { showAccessibilityDisclosure = false },
            title = { Text("Accessibility access") },
            text = { Text("Mobster reads text, content descriptions and URLs exposed by other apps through Android Accessibility to detect media. Detection is optional, processed locally, and may not work in every app. " +
                MobsterPermissionPolicy.restrictedAccessNote(android.os.Build.VERSION.SDK_INT) + " " +
                MobsterPermissionPolicy.SHARE_FALLBACK) },
            confirmButton = { TextButton(onClick = {
                prefs.edit().putBoolean("accessibility_disclosure_accepted", true).apply()
                showAccessibilityDisclosure = false
                requestAccessibilitySetup()
            }) { Text("Review Android Settings") } },
            dismissButton = { TextButton(onClick = { showAccessibilityDisclosure = false }) { Text("Cancel") } })
    }
}

@Composable
private fun SettingsGroup(title: String, content: @Composable androidx.compose.foundation.layout.ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
        MobsterSectionHeading(title.lowercase().replaceFirstChar { it.uppercase() })
        content()
        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = .45f))
    }
}

@Composable
private fun SettingsPreferenceRow(
    title: String,
    summary: String? = null,
    trailing: (@Composable () -> Unit)? = null,
    onClick: (() -> Unit)? = null
) {
    val icon = when (title) {
        "Smart download suggestions" -> Icons.Outlined.Download
        "App notifications" -> Icons.Outlined.Notifications
        "Media session access" -> Icons.Outlined.MusicNote
        "Download on Wi-Fi only" -> Icons.Outlined.Wifi
        "Default quality" -> Icons.Outlined.SmartDisplay
        "Storage path" -> Icons.Outlined.Folder
        "Detect media in other apps" -> Icons.Outlined.Search
        "About Mobster" -> Icons.Outlined.Info
        else -> Icons.Outlined.Settings
    }
    MobsterListRow(icon, title, subtitle = summary, onClick = onClick, trailing = trailing,
        horizontalPadding = 0.dp)
}

@Composable
fun AboutScreen(onBack: () -> Unit) {
    val context = LocalContext.current
    val versionName = remember(context) {
        runCatching {
            context.packageManager.getPackageInfo(context.packageName, 0).versionName
        }.getOrNull()?.takeIf { it.isNotBlank() } ?: "Unknown"
    }
    fun open(url: String) {
        try { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) } catch (_: Exception) { }
    }
    Column(Modifier.fillMaxSize().padding(horizontal = MobsterSpacing.md)) {
        Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            MobsterBackAction(onBack)
            Text("About Mobster", style = MaterialTheme.typography.titleLarge, fontWeight = androidx.compose.ui.text.font.FontWeight.SemiBold)
        }
        Column(Modifier.fillMaxWidth().weight(1f).verticalScroll(rememberScrollState()).padding(bottom = MobsterSpacing.md),
            verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
            Text("Mobster", style = MaterialTheme.typography.headlineMedium,
                fontWeight = androidx.compose.ui.text.font.FontWeight.Bold)
            Text("Version $versionName · Android app", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(Modifier.height(MobsterSpacing.md))
            MobsterListRow(Icons.Outlined.Info, "Project information", subtitle = "Source repository · inzyhere", onClick = { open("https://github.com/inzyhere/Mobster") })
            MobsterListRow(Icons.Outlined.Person, "Developer", subtitle = "@inzyhere", onClick = { open("https://github.com/inzyhere") })
            MobsterListRow(Icons.Outlined.Description, "License", onClick = { open("https://github.com/inzyhere/Mobster/blob/feature/mobster-discovery-feed/LICENSE") })
        }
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

internal fun loadMobsterSavedMedia(context: Context, audioOnly: Boolean = false): List<SavedMediaItem> {
    val found = mutableListOf<SavedMediaItem>()
    val projection = arrayOf(
        android.provider.MediaStore.MediaColumns._ID,
        android.provider.MediaStore.MediaColumns.DISPLAY_NAME,
        android.provider.MediaStore.MediaColumns.RELATIVE_PATH,
        android.provider.MediaStore.MediaColumns.MIME_TYPE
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
            val mimeCol = cursor.getColumnIndexOrThrow(android.provider.MediaStore.MediaColumns.MIME_TYPE)
            while (cursor.moveToNext()) {
                val path = cursor.getString(pathCol) ?: ""
                if (path.contains("Mobster", ignoreCase = true) || path.contains("Vidzap", ignoreCase = true)) {
                    val uri = Uri.withAppendedPath(
                        android.provider.MediaStore.Files.getContentUri("external"),
                        cursor.getLong(idCol).toString()
                    )
                    val mime = cursor.getString(mimeCol)
                    val thumbnail = if (!audioOnly && android.os.Build.VERSION.SDK_INT >= 29 && mime?.startsWith("video/", true) == true) {
                        runCatching { context.contentResolver.loadThumbnail(uri, Size(480, 270), null) }.getOrNull()
                    } else null
                    found.add(SavedMediaItem(uri, cursor.getString(nameCol), thumbnail, mime))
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
                ?.forEach { file ->
                    val mime = file.type
                    val thumbnail = if (!audioOnly && mime?.startsWith("video/", true) == true) {
                        runCatching { context.contentResolver.loadThumbnail(file.uri, Size(480, 270), null) }.getOrNull()
                    } else null
                    found.add(SavedMediaItem(file.uri, file.name ?: "Downloaded file", thumbnail, mime))
                }
        } catch (_: Exception) { }
    }
    return found.distinctBy { it.uri }
}
