@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package com.inzyhere.universalvideoextractor

import android.content.ClipboardManager
import android.content.Intent
import android.content.Context
import android.os.Bundle
import android.os.Environment
import android.widget.Toast
import android.webkit.CookieManager
import android.webkit.WebSettings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.ContentPaste
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Language
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.draw.clip
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.work.Data
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import org.json.JSONObject
import java.io.File
import java.util.UUID
import coil.compose.AsyncImage
import java.util.concurrent.TimeUnit

private data class PlaylistMediaEntry(val sourceIndex: Int, val id: String, val url: String, val title: String, val durationSeconds: Int, val thumbnail: String)

private fun missingPlaylistPositions(playlistJson: JSONObject): Set<Int> {
    val positions = playlistJson.optJSONArray("missing_indices") ?: return emptySet()
    return (0 until positions.length()).mapNotNull { offset ->
        positions.optInt(offset, 0).takeIf { it > 0 }
    }.toSet()
}

private fun parsePlaylistEntries(playlistJson: JSONObject): List<PlaylistMediaEntry> {
    val entriesJson = playlistJson.optJSONArray("entries") ?: return emptyList()
    return buildList {
        for (index in 0 until entriesJson.length()) {
            val item = entriesJson.optJSONObject(index) ?: continue
            val itemUrl = item.optString("url")
            if (!isHttpUrl(itemUrl)) continue
            val sourceIndex = item.optInt("source_index", 0)
            if (sourceIndex <= 0) continue
            add(PlaylistMediaEntry(
                sourceIndex = sourceIndex,
                id = item.optString("id", itemUrl),
                url = itemUrl,
                title = item.optString("title", "Untitled video"),
                durationSeconds = item.optInt("duration", 0),
                thumbnail = item.optString("thumbnail")
            ))
        }
    }
}

class SearchActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val incoming = intent.getStringExtra(EXTRA_ANALYZE_URL).orEmpty()
        val incomingMedia = intent.getStringExtra(EXTRA_MEDIA_URL).orEmpty()
        val incomingTitle = intent.getStringExtra(EXTRA_TITLE).orEmpty()
        val incomingRequestHeaders = intent.getStringExtra(EXTRA_REQUEST_HEADERS).orEmpty()
        val openingPlaylist = isProbablePlaylistUrl(incoming)
        setContent {
            MobsterAppTheme {
                var link by remember { mutableStateOf(incoming.ifBlank { incomingMedia }) }
                var resolvedUrl by remember { mutableStateOf(incoming.ifBlank { incomingMedia }) }
                var title by remember { mutableStateOf(incomingTitle) }
                var requestHeaders by remember { mutableStateOf(incomingRequestHeaders) }
                var playlistEntries by remember { mutableStateOf(emptyList<PlaylistMediaEntry>()) }
                val nativeOwner by MobsterSession.accountId.collectAsState()
                val legacyAuth = remember { com.google.firebase.auth.FirebaseAuth.getInstance() }
                var legacyOwner by remember { mutableStateOf(legacyAuth.currentUser?.takeUnless { it.isAnonymous }?.uid) }
                DisposableEffect(legacyAuth) {
                    val listener = com.google.firebase.auth.FirebaseAuth.AuthStateListener {
                        legacyOwner = it.currentUser?.takeUnless { user -> user.isAnonymous }?.uid
                    }
                    legacyAuth.addAuthStateListener(listener)
                    onDispose { legacyAuth.removeAuthStateListener(listener) }
                }
                val playlistOwner = nativeOwner?.let { "native:" + it } ?: legacyOwner?.let { "legacy:" + it } ?: "guest"
                val savedRevision by MobsterSavedPlaylists.changes.collectAsState()
                var savedPlaylists by remember(playlistOwner, savedRevision) {
                    mutableStateOf(MobsterSavedPlaylists.read(this@SearchActivity, playlistOwner))
                }
                var showSavedPlaylists by remember { mutableStateOf(false) }
                var playlistTotalCount by remember { mutableIntStateOf(0) }
                var selectedPlaylistPositions by remember { mutableStateOf(emptySet<Int>()) }
                var offlinePlaylistId by remember { mutableStateOf("") }
                var playlistSourceId by remember { mutableStateOf("") }
                var playlistMissingPositions by remember { mutableStateOf(emptySet<Int>()) }
                var playlistQueueing by remember { mutableStateOf(false) }
                var playlistNextStart by remember { mutableIntStateOf(31) }
                var playlistHasMore by remember { mutableStateOf(false) }
                var playlistLoadingMore by remember { mutableStateOf(false) }
                var showPlaylistQuality by remember { mutableStateOf(false) }
                var showSingleFileQuality by remember { mutableStateOf(false) }
                var playlistQuality by remember { mutableStateOf(getSharedPreferences("vidzap_settings", 0).getString("default_quality", "Best available") ?: "Best available") }
                var formats by remember { mutableStateOf(emptyList<VideoFormat>()) }
                var selected by remember { mutableStateOf("") }
                var scheduledAtMillis by remember { mutableStateOf<Long?>(null) }
                var status by remember { mutableStateOf("Share a public video link from Chrome or another app, or paste a link here.") }
                var sourceLocatorStatus by remember { mutableStateOf("") }
                var analyzing by remember { mutableStateOf(false) }
                var queueingDownload by remember { mutableStateOf(false) }
                var attempted by remember { mutableStateOf(false) }
                val scope = rememberCoroutineScope()

                fun pasteLink() {
                    val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    val text = runCatching {
                        clipboard.primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(this@SearchActivity)?.toString()
                    }.getOrNull().orEmpty().trim()
                    if (text.isNotBlank()) {
                        link = text
                        requestHeaders = ""
                        sourceLocatorStatus = ""
                        playlistEntries = emptyList()
                        playlistTotalCount = 0
                        selectedPlaylistPositions = emptySet()
                        showPlaylistQuality = false
                        showSingleFileQuality = false
                        playlistNextStart = 1
                        playlistHasMore = false
                        formats = emptyList()
                        selected = ""
                        resolvedUrl = ""
                    } else Toast.makeText(this@SearchActivity, "Clipboard is empty", Toast.LENGTH_SHORT).show()
                }

                fun queueDownload() {
                    if (selected.isBlank() || queueingDownload) return
                    val urlSnapshot = resolvedUrl.ifBlank { link.trim() }
                    val formatSnapshot = selected
                    val titleSnapshot = title.ifBlank { "Mobster download" }
                    val headersSnapshot = requestHeaders
                    val plannedStartAt = scheduledAtMillis ?: 0L
                    queueingDownload = true
                    scope.launch {
                        try {
                            withContext(Dispatchers.IO) {
                                val downloadRoot = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: filesDir
                                val jobDir = File(downloadRoot, "mobster_jobs/${UUID.randomUUID()}")
                                val headerFile = MediaRequestHeaders.persist(jobDir, headersSnapshot)
                                val input = Data.Builder()
                                    .putString(DownloadWorker.KEY_URL, urlSnapshot)
                                    .putString(DownloadWorker.KEY_FORMAT, formatSnapshot)
                                    .putString(DownloadWorker.KEY_TITLE, titleSnapshot)
                                    .putString(DownloadWorker.KEY_JOB_DIR, jobDir.absolutePath)
                                    .putLong(DownloadWorker.KEY_SCHEDULED_AT, plannedStartAt)
                                headerFile?.let { input.putString(DownloadWorker.KEY_HEADERS_FILE, it) }
                                val requestData = input.build()
                                val initialDelay = (plannedStartAt - System.currentTimeMillis()).coerceAtLeast(0L)
                                val request = OneTimeWorkRequestBuilder<DownloadWorker>()
                                    .setConstraints(DownloadWorker.networkConstraints(this@SearchActivity))
                                    .setInitialDelay(initialDelay, TimeUnit.MILLISECONDS)
                                    .setInputData(requestData)
                                    .addTag(DownloadWorker.TAG)
                                    .build()
                                DownloadTaskManager.record(this@SearchActivity, request.id, requestData)
                                WorkManager.getInstance(this@SearchActivity).enqueueUniqueWork(
                                    "mobster-download-${jobDir.name}", ExistingWorkPolicy.REPLACE, request
                                ).result.get()
                            }
                            Toast.makeText(
                                this@SearchActivity,
                                if (plannedStartAt > System.currentTimeMillis()) "Download scheduled" else "Download added to queue",
                                Toast.LENGTH_SHORT
                            ).show()
                            finish()
                        } catch (error: Exception) {
                            status = "Couldn't queue download: ${error.message ?: "Please try again."}"
                            Toast.makeText(this@SearchActivity, "Couldn't start download. Please try again.", Toast.LENGTH_LONG).show()
                        } finally {
                            queueingDownload = false
                        }
                    }
                }

                fun queueSelectedPlaylist(quality: String = playlistQuality) {
                    val selectedEntries = playlistEntries.filter { it.sourceIndex in selectedPlaylistPositions }
                    if (selectedEntries.isEmpty() || playlistQueueing) return
                    scope.launch {
                        playlistQueueing = true
                        status = "Checking the best available quality for ${selectedEntries.size} selected videos…"
                        try {
                            val groupId = offlinePlaylistId.ifBlank { UUID.randomUUID().toString().also { offlinePlaylistId = it } }
                            val sourceSnapshot = playlistEntries.sortedBy { it.sourceIndex }
                            val selectedSnapshot = selectedEntries.map { it.sourceIndex }.toSet()
                            val sourceUrlSnapshot = resolvedUrl
                            val sourceIdSnapshot = playlistSourceId
                            val playlistTitleSnapshot = title.ifBlank { "Playlist" }
                            val countSnapshot = playlistTotalCount
                            val missingSnapshot = playlistMissingPositions
                            withContext(Dispatchers.IO) {
                                MobsterOfflinePlaylistIndex.capture(this@SearchActivity, groupId, sourceUrlSnapshot,
                                    sourceIdSnapshot, playlistTitleSnapshot, countSnapshot,
                                    sourceSnapshot.map { MobsterOfflinePlaylistIndex.Entry(it.sourceIndex, it.title,
                                        sourceFingerprint = MobsterOfflinePlaylistIndex.entryFingerprint(it.id, it.url)) } +
                                        (missingSnapshot - sourceSnapshot.map { it.sourceIndex }.toSet()).map {
                                            MobsterOfflinePlaylistIndex.Entry(it, "Unavailable source item")
                                        }, selectedSnapshot)
                            }
                            val prepared = withContext(Dispatchers.IO) {
                                ensureVidzapPython(this@SearchActivity)
                                val module = Python.getInstance().getModule("ytdlp_bridge")
                                val gate = Semaphore(3)
                                selectedEntries.map { entry ->
                                    async {
                                        gate.withPermit {
                                            try {
                                                val raw = module.callAttr(
                                                    "analyze",
                                                    entry.url,
                                                    applicationInfo.nativeLibraryDir + "/libqjs.so",
                                                    intent.getStringExtra(EXTRA_SOURCE_PACKAGE).orEmpty(),
                                                    intent.getStringExtra(EXTRA_SOURCE_KIND).orEmpty().ifBlank { "playlist" },
                                                    requestHeaders
                                                ).toString()
                                                val result = JSONObject(raw)
                                                val formatId = selectPlaylistFormatId(result, quality)
                                                if (result.optBoolean("ok", true) && formatId.isNotBlank()) {
                                                    Triple(entry, formatId, result.optString("title", entry.title))
                                                } else null
                                            } catch (_: Exception) {
                                                null
                                            }
                                        }
                                    }
                                }.awaitAll().filterNotNull()
                            }
                            val plannedStartAt = scheduledAtMillis ?: 0L
                            val initialDelay = (plannedStartAt - System.currentTimeMillis()).coerceAtLeast(0L)
                            val transferable = requestHeaders.isBlank() || requestHeaders.trim() == "{}"
                            val scheduledPrimary = mutableMapOf<Pair<String, String>, Int>()
                            var queuedCount = 0
                            var reusedCount = 0
                            var aliasesCount = 0
                            prepared.forEach { preparedItem ->
                                val entry = preparedItem.first
                                val formatId = preparedItem.second
                                val extractedTitle = preparedItem.third
                                val transferIdentity = MobsterOfflinePlaylistIndex.entryFingerprint(entry.id, entry.url) to formatId
                                val decision = withContext(Dispatchers.IO) {
                                    MobsterOfflinePlaylistIndex.prepareTransfer(this@SearchActivity, groupId, entry.sourceIndex,
                                        formatId, transferable, scheduledPrimary[transferIdentity])
                                }
                                if (decision != MobsterOfflinePlaylistIndex.TransferDecision.QUEUE) {
                                    if (decision == MobsterOfflinePlaylistIndex.TransferDecision.ALIAS_PENDING) aliasesCount++
                                    else reusedCount++
                                    return@forEach
                                }
                                val downloadRoot = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: filesDir
                                val jobDir = File(downloadRoot, "mobster_jobs/${UUID.randomUUID()}")
                                val headerFile = MediaRequestHeaders.persist(jobDir, requestHeaders)
                                val input = Data.Builder()
                                    .putString(DownloadWorker.KEY_URL, entry.url)
                                    .putString(DownloadWorker.KEY_FORMAT, formatId)
                                    .putString(DownloadWorker.KEY_TITLE, extractedTitle.ifBlank { entry.title })
                                    .putString(DownloadWorker.KEY_OFFLINE_PLAYLIST_ID, groupId)
                                    .putInt(DownloadWorker.KEY_OFFLINE_PLAYLIST_POSITION, entry.sourceIndex)
                                    .putString(DownloadWorker.KEY_JOB_DIR, jobDir.absolutePath)
                                    .putLong(DownloadWorker.KEY_SCHEDULED_AT, plannedStartAt)
                                headerFile?.let { input.putString(DownloadWorker.KEY_HEADERS_FILE, it) }
                                val requestData = input.build()
                                val request = OneTimeWorkRequestBuilder<DownloadWorker>()
                                    .setConstraints(DownloadWorker.networkConstraints(this@SearchActivity))
                                    .setInitialDelay(initialDelay, TimeUnit.MILLISECONDS)
                                    .setInputData(requestData)
                                    .addTag(DownloadWorker.TAG)
                                    .build()
                                withContext(Dispatchers.IO) {
                                    DownloadTaskManager.record(this@SearchActivity, request.id, requestData)
                                    WorkManager.getInstance(this@SearchActivity).enqueueUniqueWork(
                                        "mobster-download-${jobDir.name}", ExistingWorkPolicy.REPLACE, request
                                    ).result.get()
                                }
                                queuedCount++
                                if (transferable) scheduledPrimary[transferIdentity] = entry.sourceIndex
                            }
                            if (prepared.isNotEmpty()) {
                                selectedPlaylistPositions = selectedPlaylistPositions - prepared.map { it.first.sourceIndex }.toSet()
                            }
                            status = if (prepared.isEmpty()) {
                                "None of the selected playlist items exposed downloadable formats."
                            } else {
                                "$queuedCount transfers queued · $aliasesCount repeated entries share transfers · $reusedCount already saved. Remove an existing download to replace its quality."
                            }
                            Toast.makeText(
                                this@SearchActivity,
                                if (prepared.isEmpty()) "No videos could be queued"
                                else "$queuedCount transfers queued · $reusedCount saved · $aliasesCount shared",
                                if (prepared.size < selectedEntries.size) Toast.LENGTH_LONG else Toast.LENGTH_SHORT
                            ).show()
                        } catch (error: Exception) {
                            status = "Could not queue playlist: ${error.message ?: "unknown error"}"
                            Toast.makeText(this@SearchActivity, "Couldn't start playlist downloads", Toast.LENGTH_LONG).show()
                        } finally {
                            playlistQueueing = false
                        }
                    }
                }

                fun queueSingleFilePlaylist(quality: String = playlistQuality) {
                    if (resolvedUrl.isBlank() || !isProbablePlaylistUrl(resolvedUrl) || playlistQueueing) return
                    scope.launch {
                        playlistQueueing = true
                        status = "Preparing the complete playlist for one MP4 file…"
                        try {
                            val downloadRoot = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: filesDir
                            val jobDir = File(downloadRoot, "mobster_jobs/${UUID.randomUUID()}")
                            val headerFile = MediaRequestHeaders.persist(jobDir, requestHeaders)
                            val plannedStartAt = scheduledAtMillis ?: 0L
                            val input = Data.Builder()
                                .putString(DownloadWorker.KEY_URL, resolvedUrl)
                                .putString(DownloadWorker.KEY_FORMAT, quality)
                                .putString(DownloadWorker.KEY_TITLE, title.ifBlank { "Complete playlist" })
                                .putString(DownloadWorker.KEY_JOB_DIR, jobDir.absolutePath)
                                .putBoolean(DownloadWorker.KEY_PLAYLIST_MODE, true)
                                .putLong(DownloadWorker.KEY_SCHEDULED_AT, plannedStartAt)
                            headerFile?.let { input.putString(DownloadWorker.KEY_HEADERS_FILE, it) }
                            val requestData = input.build()
                            val initialDelay = (plannedStartAt - System.currentTimeMillis()).coerceAtLeast(0L)
                            withContext(Dispatchers.IO) {
                                val request = OneTimeWorkRequestBuilder<DownloadWorker>()
                                    .setConstraints(DownloadWorker.networkConstraints(this@SearchActivity))
                                    .setInitialDelay(initialDelay, TimeUnit.MILLISECONDS)
                                    .setInputData(requestData)
                                    .addTag(DownloadWorker.TAG)
                                    .build()
                                DownloadTaskManager.record(this@SearchActivity, request.id, requestData)
                                WorkManager.getInstance(this@SearchActivity).enqueueUniqueWork(
                                    DownloadWorker.uniqueName(jobDir.name), ExistingWorkPolicy.REPLACE, request
                                ).result.get()
                            }
                            status = "Complete playlist download queued · the final output will be one MP4."
                            Toast.makeText(
                                this@SearchActivity,
                                "Complete playlist download started",
                                Toast.LENGTH_SHORT
                            ).show()
                        } catch (error: Exception) {
                            status = "Could not queue the complete playlist: ${error.message ?: "unknown error"}"
                            Toast.makeText(
                                this@SearchActivity,
                                "Couldn't start the complete playlist download",
                                Toast.LENGTH_LONG
                            ).show()
                        } finally {
                            playlistQueueing = false
                        }
                    }
                }

                fun loadMorePlaylist() {
                    if (!playlistHasMore || playlistLoadingMore || resolvedUrl.isBlank()) return
                    scope.launch {
                        playlistLoadingMore = true
                        status = "Loading more playlist videos…"
                        try {
                            val start = playlistNextStart
                            val raw = withContext(Dispatchers.IO) {
                                ensureVidzapPython(this@SearchActivity)
                                Python.getInstance().getModule("ytdlp_bridge")
                                    .callAttr(
                                        "analyze_playlist",
                                        resolvedUrl,
                                        applicationInfo.nativeLibraryDir + "/libqjs.so",
                                        requestHeaders,
                                        30,
                                        start
                                    ).toString()
                            }
                            val json = JSONObject(raw)
                            if (!json.optBoolean("ok") || !json.optBoolean("is_playlist")) {
                                throw IllegalStateException(json.optString("error", "More playlist entries are unavailable."))
                            }
                            val added = parsePlaylistEntries(json)
                            val existingPositions = playlistEntries.associateBy { it.sourceIndex }
                            require(added.all { item ->
                                existingPositions[item.sourceIndex]?.let { existing ->
                                    existing.id == item.id && existing.url == item.url
                                } ?: true
                            }) { "Playlist changed during loading. Analyze again to get updated source order." }
                            playlistMissingPositions = (playlistMissingPositions + missingPlaylistPositions(json)) -
                                added.map { it.sourceIndex }.toSet()
                            playlistEntries = (playlistEntries + added).distinctBy { it.sourceIndex }.sortedBy { it.sourceIndex }
                            // Newly loaded entries start selected, matching the initial page.
                            selectedPlaylistPositions = selectedPlaylistPositions + added.map { it.sourceIndex }
                            playlistNextStart = json.optInt("next_start", start + 30).coerceAtLeast(start + 1)
                            playlistTotalCount = maxOf(playlistTotalCount, json.optInt("playlist_count", 0))
                            playlistHasMore = json.optBoolean("has_more", false)
                            status = if (added.isEmpty()) {
                                "No downloadable videos on this page."
                            } else {
                                "Loaded ${added.size} more videos · ${playlistEntries.size} available so far."
                            }
                        } catch (error: Exception) {
                            status = "Could not load more playlist items: ${error.message ?: "unknown error"}"
                        } finally {
                            playlistLoadingMore = false
                        }
                    }
                }

                fun analyzeLink() {
                    val pageCandidate = link.trim()
                    val candidates = buildList {
                        if (isHttpUrl(pageCandidate)) add(pageCandidate)
                        if (pageCandidate == incoming && isHttpUrl(incomingMedia)) add(incomingMedia)
                    }.distinct()
                    if (candidates.isEmpty()) {
                        status = "Enter a valid http or https link."
                        attempted = true
                        return
                    }
                    scope.launch {
                        analyzing = true
                        attempted = true
                        formats = emptyList()
                        playlistEntries = emptyList()
                        playlistTotalCount = 0
                        selectedPlaylistPositions = emptySet()
                        showPlaylistQuality = false
                        showSingleFileQuality = false
                        selected = ""
                        resolvedUrl = ""
                        status = if (candidates.size > 1) "Checking page and detected player source…" else "Analyzing link…"
                        var lastError = "The source did not expose downloadable formats."
                        val baseRequestHeaders = requestHeaders
                        try {
                            for (candidate in candidates) {
                                // Reuse only this page's on-device WebView session.
                                // Cookies remain in memory here and are encrypted by
                                // MediaRequestHeaders if a user queues a download.
                                val candidateHeaders = runCatching {
                                    val merged = JSONObject(baseRequestHeaders.ifBlank { "{}" })
                                    val cookieSourceHost = android.net.Uri.parse(incomingMedia.ifBlank { incoming }).host
                                    val candidateHost = android.net.Uri.parse(candidate).host
                                    if (!cookieSourceHost.isNullOrBlank() &&
                                        !candidateHost.equals(cookieSourceHost, ignoreCase = true)
                                    ) {
                                        merged.remove("Cookie")
                                        merged.remove("cookie")
                                    }
                                    val browserCookie = CookieManager.getInstance().getCookie(candidate).orEmpty()
                                    if (browserCookie.isNotBlank() && !merged.has("Cookie") && !merged.has("cookie")) {
                                        merged.put("Cookie", browserCookie)
                                    }
                                    if (!merged.has("Referer") && !merged.has("referer")) merged.put("Referer", candidate)
                                    if (!merged.has("User-Agent") && !merged.has("user-agent")) {
                                        merged.put("User-Agent", WebSettings.getDefaultUserAgent(this@SearchActivity))
                                    }
                                    merged.toString()
                                }.getOrDefault(baseRequestHeaders)
                                if (candidateHeaders.isNotBlank()) requestHeaders = candidateHeaders
                                if (isProbablePlaylistUrl(candidate)) {
                                    val playlistRaw = withContext(Dispatchers.IO) {
                                        ensureVidzapPython(this@SearchActivity)
                                        Python.getInstance().getModule("ytdlp_bridge")
                                            .callAttr(
                                                "analyze_playlist",
                                                candidate,
                                                applicationInfo.nativeLibraryDir + "/libqjs.so",
                                                candidateHeaders
                                            ).toString()
                                    }
                                    val playlistJson = JSONObject(playlistRaw)
                                    if (playlistJson.optBoolean("is_playlist", false)) {
                                        val foundEntries = parsePlaylistEntries(playlistJson)
                                        if (foundEntries.isNotEmpty()) {
                                            playlistEntries = foundEntries
                                            offlinePlaylistId = UUID.randomUUID().toString()
                                            playlistSourceId = playlistJson.optString("playlist_id")
                                            playlistMissingPositions = missingPlaylistPositions(playlistJson)
                                            playlistTotalCount = playlistJson.optInt("playlist_count", 0).coerceAtLeast(0)
                                            playlistNextStart = playlistJson.optInt("next_start", foundEntries.size + 1)
                                            playlistHasMore = playlistJson.optBoolean("has_more", false)
                                            selectedPlaylistPositions = foundEntries.map { it.sourceIndex }.toSet()
                                            resolvedUrl = candidate
                                            title = playlistJson.optString("title", "Playlist")
                                            status = "Found ${foundEntries.size} playlist items. Select the videos to queue for download."
                                            break
                                        }
                                    } else if (playlistJson.optString("error").isNotBlank()) {
                                        lastError = playlistJson.optString("error")
                                    }
                                }
                                val raw = withContext(Dispatchers.IO) {
                                    ensureVidzapPython(this@SearchActivity)
                                    Python.getInstance().getModule("ytdlp_bridge")
                                        .callAttr(
                                            "analyze",
                                            candidate,
                                            applicationInfo.nativeLibraryDir + "/libqjs.so",
                                            intent.getStringExtra(EXTRA_SOURCE_PACKAGE).orEmpty(),
                                            intent.getStringExtra(EXTRA_SOURCE_KIND).orEmpty().ifBlank { "manual" },
                                            candidateHeaders
                                        )
                                        .toString()
                                }
                                val json = JSONObject(raw)
                                json.optJSONObject("source_locator")?.let { locator ->
                                    val total = locator.optInt("supported_extractor_count")
                                    val primary = locator.optJSONObject("primary_extractor")
                                    sourceLocatorStatus = if (primary != null) {
                                        "Source match: ${primary.optString("name", primary.optString("key"))} · $total bundled extractor entries"
                                    } else {
                                        "No dedicated site match · generic fallback available · $total bundled extractor entries"
                                    }
                                }
                                if (!json.optBoolean("ok", true)) {
                                    lastError = json.optString("error", lastError)
                                    continue
                                }
                                val array = json.optJSONArray("formats")
                                val found = buildList {
                                    if (array != null) for (i in 0 until array.length()) {
                                        val item = array.optJSONObject(i) ?: continue
                                        val id = item.optString("format_id")
                                        if (id.isBlank()) continue
                                        val resolution = item.optString("resolution", "Unknown")
                                        val ext = item.optString("ext", "media")
                                        val bytes = item.optLong("filesize", 0L)
                                        val size = if (bytes > 0) " · " + formatSize(bytes) else ""
                                        val type = when {
                                            resolution.startsWith("Audio only", true) -> "Audio"
                                            item.optBoolean("separate", false) -> "Video + audio (merge)"
                                            else -> "Video + audio"
                                        }
                                        add(VideoFormat(id, "${resolution} · ${ext} · ${type}${size}", ext, bytes))
                                    }
                                }
                                if (found.isEmpty()) {
                                    lastError = "The source was recognized, but no downloadable formats were returned."
                                    continue
                                }

                                resolvedUrl = candidate
                                title = json.optString("title", incomingTitle.ifBlank { "Media" })
                                formats = found
                                val preferred = getSharedPreferences("vidzap_settings", 0)
                                    .getString("default_quality", "Best available") ?: "Best available"
                                selected = when (preferred) {
                                    "Audio only" -> found.firstOrNull { it.label.startsWith("Audio only") }?.id
                                    "Best available" -> json.optString("default_format_id").takeIf { id -> id.isNotBlank() && found.any { it.id == id } }
                                    else -> found.firstOrNull { it.label.startsWith(preferred) }?.id
                                } ?: found.firstOrNull()?.id.orEmpty()
                                status = "Found ${found.size} downloadable format(s). Choose quality and download."
                                break
                            }
                            if (formats.isEmpty() && playlistEntries.isEmpty()) status = lastError
                        } catch (error: Exception) {
                            status = "Analysis failed: ${error.message ?: "Unknown error"}"
                        } finally {
                            analyzing = false
                        }
                    }
                }

                LaunchedEffect(incoming, incomingMedia) {
                    if (incoming.isNotBlank() || incomingMedia.isNotBlank()) analyzeLink()
                }

                // Populate the complete playlist for review; this never starts downloads.
                LaunchedEffect(playlistEntries.size, playlistHasMore, playlistLoadingMore, analyzing) {
                    if (!analyzing && playlistEntries.isNotEmpty() && playlistHasMore && !playlistLoadingMore) {
                        loadMorePlaylist()
                    }
                }

                if (showSavedPlaylists) {
                    androidx.compose.material3.AlertDialog(onDismissRequest = { showSavedPlaylists = false },
                        title = { Text("Saved playlists") },
                        text = { MobsterSavedPlaylistRows(playlistOwner, onOpen = { entry ->
                            showSavedPlaylists = false
                            startActivity(Intent(this@SearchActivity, SearchActivity::class.java)
                                .putExtra(EXTRA_ANALYZE_URL, entry.url).putExtra(EXTRA_TITLE, entry.title))
                        }, onChanged = { savedPlaylists = it }) },
                        confirmButton = { androidx.compose.material3.TextButton(onClick = { showSavedPlaylists = false }) { Text("Close") } })
                }
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    Column(
                        Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding().imePadding().padding(horizontal = MobsterSpacing.md)
                    ) {
                        Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), verticalAlignment = Alignment.CenterVertically) {
                            IconButton(onClick = { finish() }) {
                                Icon(Icons.Outlined.ArrowBack, "Back")
                            }
                            Text(if (openingPlaylist) "Playlist download" else "Find media", modifier = Modifier.weight(1f),
                                style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
                            androidx.compose.material3.TextButton(onClick = { showSavedPlaylists = true }) { Text("Saved") }
                        }
                        Column(Modifier.fillMaxWidth().weight(1f).verticalScroll(rememberScrollState())
                            .padding(bottom = MobsterSpacing.sm), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                        if (!openingPlaylist) {
                        Text("Video link", style = MaterialTheme.typography.titleSmall)
                        TextField(
                            value = link,
                            onValueChange = {
                                link = it
                                requestHeaders = ""
                                scheduledAtMillis = null
                                sourceLocatorStatus = ""
                                playlistEntries = emptyList()
                                selectedPlaylistPositions = emptySet()
                                formats = emptyList()
                                selected = ""
                                scheduledAtMillis = null
                                resolvedUrl = ""
                            },
                            modifier = Modifier.fillMaxWidth(),
                            placeholder = { Text("Paste a video or shared page URL") },
                            singleLine = true,
                            shape = RoundedCornerShape(MobsterCorners.card),
                            colors = TextFieldDefaults.colors(
                                focusedContainerColor = MaterialTheme.colorScheme.background,
                                unfocusedContainerColor = MaterialTheme.colorScheme.background,
                                focusedIndicatorColor = MaterialTheme.colorScheme.primary,
                                unfocusedIndicatorColor = MaterialTheme.colorScheme.outlineVariant
                            ),
                            trailingIcon = {
                                IconButton(onClick = { pasteLink() }) { Icon(Icons.Outlined.ContentPaste, "Paste link") }
                            }
                        )
                        }
                        Text(status, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        if (!analyzing && !openingPlaylist) {
                            MobsterListRow(Icons.Outlined.Language, "Open in Mobster Browser", onClick = {
                                startActivity(Intent(this@SearchActivity, BrowserActivity::class.java).apply {
                                    putExtra(BrowserActivity.EXTRA_START_URL, link)
                                })
                            })
                        }
                        if (playlistEntries.isNotEmpty() || formats.isNotEmpty()) {
                            DownloadScheduleSelector(
                                scheduledAtMillis = scheduledAtMillis,
                                onScheduleChanged = { scheduledAtMillis = it },
                                modifier = Modifier.fillMaxWidth()
                            )
                        }
                        if (playlistEntries.isNotEmpty()) {
                            Text(title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
                            Text(
                                if (playlistTotalCount > playlistEntries.size) {
                                    "Showing first ${playlistEntries.size} of ${playlistTotalCount} videos · ${selectedPlaylistPositions.size} selected"
                                } else {
                                    "${playlistEntries.size} videos detected · ${selectedPlaylistPositions.size} selected"
                                },
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                androidx.compose.material3.TextButton(
                                    onClick = { selectedPlaylistPositions = playlistEntries.map { it.sourceIndex }.toSet() },
                                    enabled = selectedPlaylistPositions.size != playlistEntries.size
                                ) { Text("Select all") }
                                androidx.compose.material3.TextButton(
                                    onClick = { selectedPlaylistPositions = emptySet() },
                                    enabled = selectedPlaylistPositions.isNotEmpty()
                                ) { Text("Clear") }
                            }
                            if (isProbablePlaylistUrl(resolvedUrl)) {
                                val alreadySaved = savedPlaylists.any { it.url == resolvedUrl }
                                androidx.compose.material3.TextButton(onClick = {
                                    savedPlaylists = MobsterSavedPlaylists.toggle(this@SearchActivity, playlistOwner,
                                        MobsterSavedPlaylist(resolvedUrl, title.ifBlank { "Playlist" },
                                            playlistEntries.firstOrNull()?.thumbnail.orEmpty()))
                                }, modifier = Modifier.fillMaxWidth()) {
                                    Text(if (alreadySaved) "Remove saved playlist" else "Save playlist")
                                }
                            }
                            MobsterSectionHeading("Choose videos")
                            playlistEntries.forEachIndexed { index, item ->
                                fun playEntry() {
                                    if (playlistQueueing || analyzing) return
                                    launchMobsterAudioOrActivity(this@SearchActivity, Intent(VideoRequest.ACTION).apply {
                                        putExtra(VideoRequest.EXTRA_PLAYER_URL, item.url)
                                        putExtra(VideoRequest.EXTRA_PLAYER_TITLE, item.title)
                                        putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, item.thumbnail)
                                        putExtra(VideoRequest.EXTRA_PLAYER_DURATION_SECONDS, item.durationSeconds)
                                        putExtra(VideoRequest.EXTRA_PLAYER_SURFACE, "home")
                                        putExtra(VideoRequest.EXTRA_RETURN_TO_PLAYLIST, true)
                                        putExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON,
                                            encodePlayerQueue(playlistEntries.drop(index + 1).map {
                                                PlayerQueueItem(it.url, it.title, it.thumbnail, durationSeconds = it.durationSeconds)
                                            }))
                                    })
                                }
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    if (item.thumbnail.isNotBlank()) {
                                        AsyncImage(
                                            model = item.thumbnail,
                                            contentDescription = null,
                                            modifier = Modifier.size(width = 108.dp, height = 64.dp).clip(RoundedCornerShape(8.dp)).clickable { playEntry() },
                                            contentScale = ContentScale.Crop
                                        )
                                    }
                                    Column(Modifier.weight(1f).padding(start = 10.dp).clickable { playEntry() }) {
                                        Text(item.title, style = MaterialTheme.typography.bodyMedium, maxLines = 2)
                                        if (item.durationSeconds > 0) {
                                            Text(
                                                "${item.durationSeconds / 60}:${(item.durationSeconds % 60).toString().padStart(2, '0')}",
                                                style = MaterialTheme.typography.labelSmall,
                                                color = MaterialTheme.colorScheme.onSurfaceVariant
                                            )
                                        }
                                    }
                                    Checkbox(
                                        checked = item.sourceIndex in selectedPlaylistPositions,
                                        onCheckedChange = { checked ->
                                            selectedPlaylistPositions = if (checked) {
                                                selectedPlaylistPositions + item.sourceIndex
                                            } else {
                                                selectedPlaylistPositions - item.sourceIndex
                                            }
                                        }
                                    )
                                }
                            }
                            if (playlistHasMore) {
                                OutlinedButton(
                                    onClick = { loadMorePlaylist() },
                                    enabled = !playlistLoadingMore && !playlistQueueing && !analyzing,
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    if (playlistLoadingMore) CircularProgressIndicator(Modifier.height(16.dp), strokeWidth = 2.dp)
                                    else Icon(Icons.Outlined.Search, null)
                                    Spacer(Modifier.padding(horizontal = 4.dp))
                                    Text(if (playlistLoadingMore) "Loading more…" else "Load next 30 videos")
                                }
                            }
                            androidx.compose.material3.TextButton(
                                onClick = { showSingleFileQuality = true },
                                enabled = !playlistQueueing && !analyzing,
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                Icon(Icons.Outlined.Download, null)
                                Spacer(Modifier.padding(horizontal = 4.dp))
                                Text("Download complete playlist as one MP4")
                            }
                            if (showSingleFileQuality) {
                                androidx.compose.material3.ModalBottomSheet(
                                    onDismissRequest = { showSingleFileQuality = false },
                                    containerColor = MaterialTheme.colorScheme.background,
                                    contentColor = MaterialTheme.colorScheme.onBackground
                                ) {
                                    Column(
                                        Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(MobsterSpacing.md),
                                        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)
                                    ) {
                                        Text(
                                            "Choose video quality",
                                            style = MaterialTheme.typography.titleMedium,
                                            fontWeight = FontWeight.SemiBold
                                        )
                                        Text(
                                            "Mobster downloads the playlist in order, uses the best common quality (up to 1080p), normalizes the videos and combines them into one MP4. It can take longer and needs extra free storage. The limit is 1,000 videos.",
                                            style = MaterialTheme.typography.bodySmall,
                                            color = MaterialTheme.colorScheme.onSurfaceVariant
                                        )
                                        listOf("Best available", "1080p", "720p", "480p", "360p").forEach { quality ->
                                            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                                                RadioButton(
                                                    selected = playlistQuality == quality,
                                                    onClick = { playlistQuality = quality }
                                                )
                                                Text(quality, style = MaterialTheme.typography.bodyMedium)
                                            }
                                        }
                                        Button(
                                            onClick = {
                                                queueSingleFilePlaylist(playlistQuality)
                                                showSingleFileQuality = false
                                            },
                                            enabled = !playlistQueueing && resolvedUrl.isNotBlank(),
                                            modifier = Modifier.fillMaxWidth().height(52.dp)
                                        ) {
                                            if (playlistQueueing) {
                                                CircularProgressIndicator(Modifier.height(18.dp), strokeWidth = 2.dp)
                                            } else {
                                                Icon(Icons.Outlined.Download, null)
                                            }
                                            Spacer(Modifier.padding(horizontal = 4.dp))
                                            Text("Download as one MP4")
                                        }
                                        OutlinedButton(
                                            onClick = { showSingleFileQuality = false },
                                            modifier = Modifier.fillMaxWidth()
                                        ) {
                                            Text("Cancel")
                                        }
                                    }
                                }
                            }
                            androidx.compose.material3.TextButton(
                                onClick = {
                                    selectedPlaylistPositions = playlistEntries.map { it.sourceIndex }.toSet()
                                    showPlaylistQuality = true
                                },
                                enabled = !playlistQueueing && !analyzing && !playlistLoadingMore && !playlistHasMore,
                                modifier = Modifier.fillMaxWidth().height(54.dp)
                            ) {
                                Icon(Icons.Outlined.Download, null)
                                Spacer(Modifier.padding(horizontal = 4.dp))
                                Text(if (playlistLoadingMore || playlistHasMore) "Loading playlist…" else "Download all (${if (playlistTotalCount > 0) playlistTotalCount else playlistEntries.size})")
                            }
                            if (showPlaylistQuality) {
                                androidx.compose.material3.ModalBottomSheet(
                                    onDismissRequest = { showPlaylistQuality = false },
                                    containerColor = MaterialTheme.colorScheme.background,
                                    contentColor = MaterialTheme.colorScheme.onBackground
                                ) {
                                    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                                        Text("Choose download quality", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                                        listOf("Best available", "1080p", "720p", "480p", "360p", "Audio only").forEach { quality ->
                                            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                                                RadioButton(selected = playlistQuality == quality, onClick = { playlistQuality = quality })
                                                Text(quality, style = MaterialTheme.typography.bodyMedium)
                                            }
                                        }
                                        Button(
                                            onClick = { queueSelectedPlaylist(playlistQuality); showPlaylistQuality = false },
                                            enabled = selectedPlaylistPositions.isNotEmpty() && !playlistQueueing,
                                            modifier = Modifier.fillMaxWidth().height(52.dp)
                                        ) {
                                            if (playlistQueueing) CircularProgressIndicator(Modifier.height(18.dp), strokeWidth = 2.dp)
                                            else Icon(Icons.Outlined.Download, null)
                                            Spacer(Modifier.padding(horizontal = 4.dp))
                                            Text("Download ${selectedPlaylistPositions.size} videos")
                                        }
                                        OutlinedButton(onClick = { showPlaylistQuality = false }, modifier = Modifier.fillMaxWidth()) { Text("Cancel") }
                                    }
                                }
                            }

                        }
                        if (formats.isNotEmpty()) {
                            Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                            Text("Quality", style = MaterialTheme.typography.titleSmall)
                            formats.take(20).forEach { format ->
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    RadioButton(selected = selected == format.id, onClick = { selected = format.id })
                                    Text(format.label, style = MaterialTheme.typography.bodyMedium)
                                }
                            }
                            Button(onClick = { queueDownload() }, enabled = selected.isNotBlank() && !analyzing && !queueingDownload, modifier = Modifier.fillMaxWidth()) {
                                Icon(Icons.Outlined.Download, null)
                                Spacer(Modifier.padding(horizontal = 4.dp))
                                Text(if (queueingDownload) "Starting…" else "Download")
                            }
                        }
                        if (attempted && formats.isEmpty() && playlistEntries.isEmpty() && !analyzing) {
                            Text("If the source requires sign-in, uses DRM, or hides its media URL, Mobster may not be able to extract it.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        }
                        if (playlistEntries.isNotEmpty()) {
                            Button(
                                onClick = { showPlaylistQuality = true },
                                enabled = selectedPlaylistPositions.isNotEmpty() && !playlistQueueing && !analyzing,
                                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).padding(bottom = 8.dp),
                                shape = RoundedCornerShape(24.dp)
                            ) {
                                if (playlistQueueing) CircularProgressIndicator(Modifier.height(18.dp), strokeWidth = 2.dp)
                                else Icon(Icons.Outlined.Download, null)
                                Spacer(Modifier.padding(horizontal = 4.dp))
                                Text(
                                    if (playlistQueueing) "Preparing downloads…"
                                    else "Choose download quality (${selectedPlaylistPositions.size})"
                                )
                            }
                        }
                        if (!openingPlaylist) {
                        Button(onClick = { analyzeLink() }, enabled = !analyzing && link.isNotBlank(), modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).padding(bottom = 8.dp), shape = RoundedCornerShape(24.dp)) {
                            if (analyzing) CircularProgressIndicator(Modifier.height(18.dp), strokeWidth = 2.dp)
                            else Icon(Icons.Outlined.Search, null)
                            Spacer(Modifier.padding(horizontal = 4.dp))
                            Text(if (analyzing) "Analyzing…" else "Find media")
                        }
                        }
                    }
                }
            }
        }
    }

    companion object {
        const val EXTRA_ANALYZE_URL = "com.inzyhere.vidzap.ANALYZE_URL"
        const val EXTRA_AUTO_QUEUE_PLAYLIST = "com.inzyhere.mobster.AUTO_QUEUE_PLAYLIST"
        const val EXTRA_MEDIA_URL = "com.inzyhere.vidzap.MEDIA_URL"
        const val EXTRA_TITLE = "com.inzyhere.vidzap.MEDIA_TITLE"
        const val EXTRA_REQUEST_HEADERS = "com.inzyhere.vidzap.REQUEST_HEADERS"
        const val EXTRA_SOURCE_PACKAGE = "com.inzyhere.vidzap.SOURCE_PACKAGE"
        const val EXTRA_SOURCE_KIND = "com.inzyhere.vidzap.SOURCE_KIND"
        const val EXTRA_SHARE_DIAGNOSTICS = "com.inzyhere.vidzap.SHARE_DIAGNOSTICS"
    }
}

private fun selectPlaylistFormatId(result: JSONObject, preferredQuality: String): String {
    val fallback = result.optString("default_format_id")
    val formats = result.optJSONArray("formats") ?: return fallback
    val candidates = (0 until formats.length()).mapNotNull { index ->
        formats.optJSONObject(index)?.takeIf { it.optString("format_id").isNotBlank() }
    }
    val preferred = when (preferredQuality) {
        "Best available" -> null
        "Audio only" -> candidates.firstOrNull {
            it.optString("resolution").startsWith("Audio only", ignoreCase = true)
        }
        else -> {
            val targetHeight = Regex("\\d+").find(preferredQuality)?.value?.toIntOrNull()
            if (targetHeight == null) null else {
                val videoFormats = candidates.filter { it.optInt("height", 0) > 0 }
                videoFormats.filter { it.optInt("height") <= targetHeight }
                    .maxByOrNull { it.optInt("height") }
                    ?: videoFormats.minByOrNull { it.optInt("height") }
            }
        }
    }
    return preferred?.optString("format_id")?.takeIf { it.isNotBlank() } ?: fallback
}

internal fun isProbablePlaylistUrl(value: String): Boolean {
    val uri = runCatching { java.net.URI(value) }.getOrNull() ?: return false
    val path = uri.path.orEmpty().lowercase()
    val query = uri.rawQuery.orEmpty().lowercase()
    val hasPlaylistParameter = query.split('&').any { parameter ->
        val key = parameter.substringBefore('=')
        key == "list" || key == "playlist" || key == "album"
    }
    return hasPlaylistParameter || path.contains("/playlist") ||
        path.contains("/sets/") || path.contains("/albums/")
}

private fun formatSize(bytes: Long): String {
    val mb = bytes / (1024.0 * 1024.0)
    return java.text.DecimalFormat("0.0").format(mb) + " MB"
}


private fun isHttpUrl(value: String): Boolean {
    val uri = runCatching { java.net.URI(value) }.getOrNull() ?: return false
    return (uri.scheme.equals("https", true) || uri.scheme.equals("http", true)) &&
        !uri.host.isNullOrBlank()
}
