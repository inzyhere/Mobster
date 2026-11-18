package com.inzyhere.universalvideoextractor

import android.content.ContentValues
import android.net.Uri
import android.media.MediaExtractor
import android.media.MediaMuxer
import android.media.MediaCodec
import android.media.MediaFormat
import java.nio.ByteBuffer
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
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.foundation.Image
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
            background = Color.Black,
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
            background = Color.White,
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
    var activeTab by remember { mutableIntStateOf(0) }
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
            val preferredQuality = context.getSharedPreferences("vidzap_settings", 0)
                .getString("default_quality", "Best available") ?: "Best available"
            selected = when (preferredQuality) {
                "Best available" -> found.firstOrNull()?.id.orEmpty()
                "Audio only" -> found.firstOrNull { it.label.startsWith("Audio only") }?.id
                    ?: found.firstOrNull()?.id.orEmpty()
                else -> found.firstOrNull { it.label.startsWith(preferredQuality) }?.id
                    ?: found.firstOrNull()?.id.orEmpty()
            }
            status = if (found.isEmpty()) {
                "The link was recognized, but no compatible combined or mergeable MP4/M4A formats were found."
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
            val source = if (json.optBoolean("needs_merge", false)) {
                val video = File(json.getString("video_path"))
                val audio = File(json.getString("audio_path"))
                withContext(Dispatchers.IO) { mergeSeparateStreams(video, audio) }.also {
                    video.delete()
                    audio.delete()
                }
            } else {
                File(json.getString("path"))
            }
            val savedUri = withContext(Dispatchers.IO) { copyToDownloads(source, context) }
            val destination = context.getSharedPreferences("vidzap_settings", 0)
                .getString("download_location", "Downloads/Vidzap") ?: "Downloads/Vidzap"
            status = if (savedUri != null) {
                "Saved to $destination: ${source.name}"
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
        containerColor = MaterialTheme.colorScheme.background,
        bottomBar = {
            NavigationBar {
                val tabs = listOf("Home", "Browser", "Downloads", "Settings", "About")
                val glyphs = listOf("⌂", "◎", "↓", "⚙", "ⓘ")
                tabs.forEachIndexed { index, label ->
                    NavigationBarItem(selected = activeTab == index, onClick = { activeTab = index },
                        icon = { Text(glyphs[index], style = MaterialTheme.typography.titleMedium) },
                        label = { Text(label, maxLines = 1) })
                }
            }
        }
    ) { padding ->
        if (activeTab == 0) {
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
                    Image(
                        painter = painterResource(id = R.drawable.ic_vidzap),
                        contentDescription = "Vidzap logo",
                        modifier = Modifier.size(46.dp)
                    )
                    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text("Vidzap", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                        Text("VIDEO DOWNLOADER", style = MaterialTheme.typography.labelSmall,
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
                            Text("${formats.size} quality option(s) available",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.65f))
                        }
                    }
                    Text("Choose quality", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    if (formats.isEmpty()) {
                        Text("No compatible MP4 video + M4A audio formats were found for this link.",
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
        } else {
            when (activeTab) {
                1 -> Box(Modifier.fillMaxSize().padding(padding)) {
                    BrowserScreen { pageUrl ->
                        url = pageUrl
                        activeTab = 0
                        scope.launch { analyze() }
                    }
                }
                2 -> Box(Modifier.fillMaxSize().padding(padding)) { DownloadsScreen() }
                3 -> Box(Modifier.fillMaxSize().padding(padding)) { SettingsScreen() }
                4 -> Box(Modifier.fillMaxSize().padding(padding)) { AboutScreen() }
            }
        }
    }
}

private fun formatSize(bytes: Long): String {
    val mb = bytes / (1024.0 * 1024.0)
    return DecimalFormat("0.0").format(mb) + " MB"
}

private fun copyToDownloads(source: File, context: android.content.Context): Uri? {
    if (android.os.Build.VERSION.SDK_INT < 29) return null
    val folder = context.getSharedPreferences("vidzap_settings", 0)
        .getString("download_location", "Downloads/Vidzap") ?: "Downloads/Vidzap"
    val relativePath = if (folder.startsWith("Movies/")) {
        Environment.DIRECTORY_MOVIES + "/Vidzap"
    } else {
        Environment.DIRECTORY_DOWNLOADS + "/Vidzap"
    }
    val mime = when (source.extension.lowercase()) {
        "mp4", "m4v" -> "video/mp4"
        "webm" -> "video/webm"
        "mp3" -> "audio/mpeg"
        "m4a", "aac" -> "audio/mp4"
        else -> "application/octet-stream"
    }
    val values = ContentValues().apply {
        put(MediaStore.MediaColumns.DISPLAY_NAME, source.name)
        put(MediaStore.MediaColumns.MIME_TYPE, mime)
        put(MediaStore.MediaColumns.RELATIVE_PATH, relativePath)
    }
    val collection = if (folder.startsWith("Movies/")) {
        MediaStore.Video.Media.EXTERNAL_CONTENT_URI
    } else {
        MediaStore.Downloads.EXTERNAL_CONTENT_URI
    }
    val uri = context.contentResolver.insert(collection, values) ?: return null
    context.contentResolver.openOutputStream(uri)?.use { output ->
        source.inputStream().use { input -> input.copyTo(output) }
    }
    return uri
}


/**
 * Muxes an MP4 video-only stream and an M4A/AAC audio-only stream without
 * transcoding. This supports compatible MP4 codecs on the current Android device.
 */
private fun mergeSeparateStreams(videoFile: File, audioFile: File): File {
    if (!videoFile.isFile || !audioFile.isFile) {
        throw IllegalStateException("One of the downloaded media streams is missing.")
    }

    val outputFile = File(videoFile.parentFile, videoFile.nameWithoutExtension + "_Vidzap.mp4")
    if (outputFile.exists()) outputFile.delete()

    val videoExtractor = MediaExtractor()
    val audioExtractor = MediaExtractor()
    var muxer: MediaMuxer? = null
    var muxerStarted = false

    try {
        videoExtractor.setDataSource(videoFile.absolutePath)
        audioExtractor.setDataSource(audioFile.absolutePath)

        var videoSourceTrack = -1
        var audioSourceTrack = -1
        var videoFormat: MediaFormat? = null
        var audioFormat: MediaFormat? = null

        for (i in 0 until videoExtractor.trackCount) {
            val format = videoExtractor.getTrackFormat(i)
            if (format.getString(MediaFormat.KEY_MIME)?.startsWith("video/") == true) {
                videoSourceTrack = i
                videoFormat = format
                break
            }
        }
        for (i in 0 until audioExtractor.trackCount) {
            val format = audioExtractor.getTrackFormat(i)
            if (format.getString(MediaFormat.KEY_MIME)?.startsWith("audio/") == true) {
                audioSourceTrack = i
                audioFormat = format
                break
            }
        }
        if (videoSourceTrack < 0 || audioSourceTrack < 0 ||
            videoFormat == null || audioFormat == null
        ) {
            throw IllegalStateException("The selected streams do not contain compatible audio and video tracks.")
        }

        videoExtractor.selectTrack(videoSourceTrack)
        audioExtractor.selectTrack(audioSourceTrack)

        muxer = MediaMuxer(outputFile.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
        val outputVideoTrack = muxer.addTrack(videoFormat)
        val outputAudioTrack = muxer.addTrack(audioFormat)
        muxer.start()
        muxerStarted = true

        fun copySamples(extractor: MediaExtractor, outputTrack: Int, format: MediaFormat) {
            val maxInput = if (format.containsKey(MediaFormat.KEY_MAX_INPUT_SIZE)) {
                format.getInteger(MediaFormat.KEY_MAX_INPUT_SIZE)
            } else {
                1024 * 1024
            }
            val buffer = ByteBuffer.allocateDirect(maxOf(maxInput, 1024 * 1024))
            val info = MediaCodec.BufferInfo()
            while (true) {
                buffer.clear()
                val sampleSize = extractor.readSampleData(buffer, 0)
                if (sampleSize < 0) break
                info.set(0, sampleSize, extractor.sampleTime, extractor.sampleFlags)
                muxer!!.writeSampleData(outputTrack, buffer, info)
                if (!extractor.advance()) break
            }
        }

        copySamples(videoExtractor, outputVideoTrack, videoFormat)
        copySamples(audioExtractor, outputAudioTrack, audioFormat)
        return outputFile
    } catch (e: Exception) {
        outputFile.delete()
        throw IllegalStateException("Could not combine the separate streams: \${e.message}", e)
    } finally {
        if (muxerStarted) {
            try { muxer?.stop() } catch (_: Exception) {}
        }
        try { muxer?.release() } catch (_: Exception) {}
        videoExtractor.release()
        audioExtractor.release()
    }
}
