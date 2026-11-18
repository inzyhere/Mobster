package com.inzyhere.universalvideoextractor

import android.content.ContentValues
import android.net.Uri
import android.os.Bundle
import android.os.Environment
import android.provider.MediaStore
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import kotlinx.coroutines.launch
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.text.DecimalFormat

data class VideoFormat(
    val id: String,
    val label: String,
    val ext: String,
    val bytes: Long
)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (!Python.isStarted()) Python.start(AndroidPlatform(this))
        setContent { MaterialTheme { ExtractorScreen() } }
    }
}

@Composable
private fun ExtractorScreen() {
    val context = LocalContext.current
    var url by remember { mutableStateOf("") }
    var title by remember { mutableStateOf("") }
    var formats by remember { mutableStateOf(emptyList<VideoFormat>()) }
    var selected by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("Paste a video URL to get started.") }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    suspend fun analyze() {
        busy = true
        status = "Analyzing URL…"
        formats = emptyList()
        try {
            val result = withContext(Dispatchers.IO) {
                Python.getInstance().getModule("ytdlp_bridge")
                    .callAttr("analyze", url.trim()).toString()
            }
            val json = JSONObject(result)
            if (!json.optBoolean("ok", true)) {
                val error = json.optString("error", "Unknown extraction error")
                val host = json.optString("host", "unknown host")
                val version = json.optString("yt_dlp_version", "unknown")
                val diagnostics = json.optString("diagnostics", "No extra extractor details.")
                status = "Analysis failed for $host: $error\\nyt-dlp version: $version\\n\\nDiagnostics:\\n$diagnostics"
                return
            }
            title = json.optString("title", "Video")
            val array = json.getJSONArray("formats")
            val found = buildList {
                for (i in 0 until array.length()) {
                    val f = array.getJSONObject(i)
                    val bytes = f.optLong("filesize", 0L)
                    val size = if (bytes > 0) " • " + formatSize(bytes) else ""
                    add(VideoFormat(
                        f.getString("format_id"),
                        f.optString("resolution", "Unknown") + " • " +
                            f.optString("ext", "video") + size,
                        f.optString("ext", "mp4"),
                        bytes
                    ))
                }
            }
            formats = found
            selected = found.firstOrNull()?.id.orEmpty()
            status = if (found.isEmpty()) {
                "No combined audio + video formats found. This first version doesn't merge separate streams yet."
            } else {
                "Found ${found.size} downloadable format(s). Choose a quality."
            }
        } catch (e: Exception) {
            status = "Could not analyze this URL: ${e.message ?: "Unknown error"}"
        } finally {
            busy = false
        }
    }

    suspend fun startDownload() {
        busy = true
        status = "Downloading… Keep the app open for this first test."
        try {
            val outputDir = File(context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS), "uve")
            val result = withContext(Dispatchers.IO) {
                Python.getInstance().getModule("ytdlp_bridge")
                    .callAttr("download", url.trim(), selected, outputDir.absolutePath).toString()
            }
            val json = JSONObject(result)
            val source = File(json.getString("path"))
            val savedUri = withContext(Dispatchers.IO) { copyToDownloads(source, context) }
            status = if (savedUri != null) "Saved to Downloads/UniversalVideoExtractor: ${source.name}" else
                "Downloaded to app storage: ${source.absolutePath}"
        } catch (e: Exception) {
            status = "Download failed: ${e.message ?: "Unknown error"}"
        } finally {
            busy = false
        }
    }

    Scaffold { padding ->
        Column(
            modifier = Modifier.fillMaxSize().padding(padding).padding(20.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            Text("Universal Video Extractor", style = MaterialTheme.typography.headlineSmall,
                fontWeight = FontWeight.Bold)
            Text("Paste a link, inspect available formats, and download content you are authorized to save.",
                style = MaterialTheme.typography.bodyMedium)
            OutlinedTextField(
                value = url, onValueChange = { url = it },
                modifier = Modifier.fillMaxWidth(),
                label = { Text("Video URL") },
                placeholder = { Text("https://example.com/video") },
                singleLine = true
            )
            Button(
                onClick = { scope.launch { analyze() } },
                enabled = !busy && url.isNotBlank(),
                modifier = Modifier.fillMaxWidth()
            ) { Text("Analyze") }
            Button(
                onClick = { scope.launch { startDownload() } },
                enabled = !busy && formats.isNotEmpty() && selected.isNotBlank(),
                modifier = Modifier.fillMaxWidth()
            ) { Text("Download") }
            Text(status, style = MaterialTheme.typography.bodyMedium)
            if (busy) LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
            if (title.isNotBlank()) {
                Text(title, fontWeight = FontWeight.SemiBold)
                Text("Available qualities", style = MaterialTheme.typography.titleMedium)
                formats.forEach { item ->
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        RadioButton(selected == item.id, onClick = { selected = item.id })
                        Text(item.label)
                    }
                }
            }
            Text("Note: This initial build supports formats containing both audio and video. Separate audio/video merging will be added with an FFmpeg component.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

private fun formatSize(bytes: Long): String {
    val mb = bytes / (1024.0 * 1024.0)
    return DecimalFormat("0.0").format(mb) + " MB"
}

private fun copyToDownloads(source: File, context: android.content.Context): Uri? {
    if (android.os.Build.VERSION.SDK_INT < 29) return null
    val values = ContentValues().apply {
        put(MediaStore.MediaColumns.DISPLAY_NAME, source.name)
        put(MediaStore.MediaColumns.MIME_TYPE, if (source.extension == "mp4") "video/mp4" else "video/*")
        put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/UniversalVideoExtractor")
    }
    val uri = context.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: return null
    context.contentResolver.openOutputStream(uri)?.use { output ->
        source.inputStream().use { input -> input.copyTo(output) }
    }
    return uri
}
