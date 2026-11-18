package com.inzyhere.universalvideoextractor

import android.content.ContentValues
import android.net.Uri
import android.os.Bundle
import android.os.Environment
import android.provider.MediaStore
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.graphics.Color
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.text.DecimalFormat

private val Navy = Color(0xFF102544)
private val Blue = Color(0xFF2864D7)
private val PaleBlue = Color(0xFFEAF1FF)
private val DarkBackground = Color(0xFF0B1220)
private val DarkSurface = Color(0xFF151F31)
private val DarkBlue = Color(0xFF8DB4FF)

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
        setContent { ExtractorApp() }
    }
}

@Composable
private fun ExtractorApp() {
    var darkMode by remember { mutableStateOf(false) }
    val scheme = if (darkMode) {
        darkColorScheme(
            primary = DarkBlue,
            onPrimary = Color(0xFF07152C),
            secondary = Color(0xFF9CB9EA),
            background = DarkBackground,
            surface = DarkSurface,
            onSurface = Color(0xFFE8EEF8),
            onBackground = Color(0xFFE8EEF8),
            surfaceVariant = Color(0xFF202D43),
            outline = Color(0xFF34445E)
        )
    } else {
        lightColorScheme(
            primary = Blue,
            onPrimary = Color.White,
            secondary = Navy,
            background = Color(0xFFF5F7FC),
            surface = Color.White,
            onSurface = Navy,
            onBackground = Navy,
            surfaceVariant = PaleBlue,
            outline = Color(0xFFDCE4F1)
        )
    }
    MaterialTheme(colorScheme = scheme) {
        ExtractorScreen(darkMode = darkMode, onThemeChange = { darkMode = it })
    }
}

@Composable
private fun ExtractorScreen(darkMode: Boolean, onThemeChange: (Boolean) -> Unit) {
    val context = LocalContext.current
    var url by remember { mutableStateOf("") }
    var title by remember { mutableStateOf("") }
    var formats by remember { mutableStateOf(emptyList<VideoFormat>()) }
    var selected by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("Paste a video link to get started.") }
    var diagnostics by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var analyzed by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val cardShape = RoundedCornerShape(22.dp)

    suspend fun analyze() {
        busy = true
        analyzed = false
        title = ""
        formats = emptyList()
        diagnostics = ""
        status = "Analyzing link…"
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
                diagnostics = json.optString("diagnostics", "No additional extractor details.")
                status = "Couldn't analyze $host: $error\nyt-dlp version: $version"
                analyzed = true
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
                "The link was recognized, but no combined audio + video formats were found. Separate-stream merging isn't included yet."
            } else {
                "Found ${found.size} downloadable format(s). Choose a quality."
            }
            analyzed = true
        } catch (e: Exception) {
            status = "Analysis error: ${e.message ?: "Unknown error"}"
            analyzed = true
        } finally {
            busy = false
        }
    }

    suspend fun startDownload() {
        busy = true
        status = "Downloading… Keep the app open for this first test."
        diagnostics = ""
        try {
            val outputDir = File(context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS), "uve")
            val result = withContext(Dispatchers.IO) {
                Python.getInstance().getModule("ytdlp_bridge")
                    .callAttr("download", url.trim(), selected, outputDir.absolutePath).toString()
            }
            val json = JSONObject(result)
            val source = File(json.getString("path"))
            val savedUri = withContext(Dispatchers.IO) { copyToDownloads(source, context) }
            status = if (savedUri != null) {
                "Saved to Downloads/UniversalVideoExtractor: ${source.name}"
            } else {
                "Downloaded to app storage: ${source.absolutePath}"
            }
        } catch (e: Exception) {
            status = "Download failed: ${e.message ?: "Unknown error"}"
        } finally {
            busy = false
        }
    }

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background
    ) { padding ->
        Column(
            modifier = Modifier.fillMaxSize()
                .padding(padding)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp, vertical = 18.dp),
            verticalArrangement = Arrangement.spacedBy(18.dp)
        ) {
            // Header
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Surface(
                        shape = RoundedCornerShape(15.dp),
                        color = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.size(46.dp)
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            Text("U", color = MaterialTheme.colorScheme.onPrimary,
                                style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                        }
                    }
                    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text("Universal", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                        Text("VIDEO EXTRACTOR", style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.62f))
                    }
                }
                OutlinedButton(
                    onClick = { onThemeChange(!darkMode) },
                    shape = RoundedCornerShape(50),
                    contentPadding = PaddingValues(horizontal = 14.dp, vertical = 8.dp)
                ) {
                    Text(if (darkMode) "☀ Light" else "☾ Dark")
                }
            }

            // Intro / primary action card
            Card(
                shape = cardShape,
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                elevation = CardDefaults.cardElevation(defaultElevation = 3.dp),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.55f))
            ) {
                Column(
                    modifier = Modifier.fillMaxWidth().padding(20.dp),
                    verticalArrangement = Arrangement.spacedBy(14.dp)
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        Text("Download a video", style = MaterialTheme.typography.headlineSmall,
                            fontWeight = FontWeight.Bold)
                        Text("Paste a public video link to inspect available formats.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.68f))
                    }
                    OutlinedTextField(
                        value = url,
                        onValueChange = { url = it },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text("Video URL") },
                        placeholder = { Text("https://…") },
                        singleLine = true,
                        shape = RoundedCornerShape(15.dp)
                    )
                    Button(
                        onClick = { scope.launch { analyze() } },
                        enabled = !busy && url.isNotBlank(),
                        modifier = Modifier.fillMaxWidth().height(52.dp),
                        shape = RoundedCornerShape(15.dp)
                    ) {
                        Text(if (busy && status.startsWith("Analyzing")) "Analyzing…" else "Analyze link",
                            fontWeight = FontWeight.SemiBold)
                    }
                }
            }

            // Status card
            Card(
                shape = RoundedCornerShape(18.dp),
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = if (darkMode) 0.72f else 0.78f)
                ),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.45f))
            ) {
                Column(
                    modifier = Modifier.fillMaxWidth().padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(9.dp)
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("●", color = MaterialTheme.colorScheme.primary)
                        Text("ACTIVITY", style = MaterialTheme.typography.labelMedium,
                            fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.primary)
                    }
                    Text(status, style = MaterialTheme.typography.bodyMedium)
                    if (busy) LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                    if (diagnostics.isNotBlank()) {
                        HorizontalDivider(color = MaterialTheme.colorScheme.outline.copy(alpha = 0.5f))
                        Text("TECHNICAL DETAILS", style = MaterialTheme.typography.labelSmall,
                            fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.primary)
                        Text(diagnostics, style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.78f))
                    }
                }
            }

            if (title.isNotBlank()) {
                Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("Video details", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Card(
                        shape = RoundedCornerShape(18.dp),
                        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.5f))
                    ) {
                        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                                maxLines = 3, overflow = TextOverflow.Ellipsis)
                            Text("${formats.size} combined format(s) available",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.65f))
                        }
                    }
                    Text("Choose quality", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    if (formats.isEmpty()) {
                        Text("No compatible combined formats were returned. This version cannot merge separate audio and video streams yet.",
                            style = MaterialTheme.typography.bodyMedium)
                    } else {
                        formats.forEach { item ->
                            Card(
                                onClick = { selected = item.id },
                                shape = RoundedCornerShape(16.dp),
                                colors = CardDefaults.cardColors(
                                    containerColor = if (selected == item.id)
                                        MaterialTheme.colorScheme.primary.copy(alpha = if (darkMode) 0.18f else 0.08f)
                                    else MaterialTheme.colorScheme.surface
                                ),
                                border = BorderStroke(
                                    if (selected == item.id) 1.5.dp else 1.dp,
                                    if (selected == item.id) MaterialTheme.colorScheme.primary
                                    else MaterialTheme.colorScheme.outline.copy(alpha = 0.5f)
                                ),
                                elevation = CardDefaults.cardElevation(defaultElevation = if (selected == item.id) 2.dp else 0.dp)
                            ) {
                                Row(
                                    modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 7.dp),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    RadioButton(selected == item.id, onClick = { selected = item.id })
                                    Spacer(Modifier.width(8.dp))
                                    Text(item.label, style = MaterialTheme.typography.bodyMedium,
                                        fontWeight = if (selected == item.id) FontWeight.SemiBold else FontWeight.Normal)
                                }
                            }
                        }
                        Button(
                            onClick = { scope.launch { startDownload() } },
                            enabled = !busy && selected.isNotBlank(),
                            modifier = Modifier.fillMaxWidth().height(52.dp),
                            shape = RoundedCornerShape(15.dp)
                        ) {
                            Text("Download selected quality", fontWeight = FontWeight.SemiBold)
                        }
                    }
                }
            }

            Text(
                "Only download media you own or are authorized to save. Some websites and formats may not be supported.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.58f)
            )
            Spacer(Modifier.height(8.dp))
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
