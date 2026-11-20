package com.inzyhere.universalvideoextractor

import android.content.Context
import android.app.DatePickerDialog
import android.app.TimePickerDialog
import android.os.Environment
import android.text.format.DateFormat
import android.widget.Toast
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Checkbox
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.work.Data
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.util.Calendar
import java.util.Date
import java.util.Locale
import java.text.SimpleDateFormat
import java.util.UUID
import java.util.concurrent.TimeUnit

private data class SheetDownloadFormat(val id: String, val label: String, val audioOnly: Boolean)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DownloadOptionsSheet(
    url: String,
    mediaTitle: String,
    onDismiss: () -> Unit,
    headersJson: String = ""
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var formats by remember(url, headersJson) { mutableStateOf(emptyList<SheetDownloadFormat>()) }
    var selected by remember(url, headersJson) { mutableStateOf<Set<String>>(emptySet()) }
    var status by remember(url, headersJson) { mutableStateOf("Checking available qualities…") }
    var analyzing by remember(url, headersJson) { mutableStateOf(true) }
    var queueing by remember(url, headersJson) { mutableStateOf(false) }
    var startDelayHours by remember(url, headersJson) { mutableStateOf(0) }
    var scheduledAtMillis by remember(url, headersJson) { mutableStateOf<Long?>(null) }
    var audioOutputFormat by remember(url, headersJson) { mutableStateOf("original") }

    fun chooseExactSchedule() {
        val now = Calendar.getInstance()
        DatePickerDialog(
            context,
            { _, year, month, day ->
                val selectedDate = Calendar.getInstance().apply {
                    set(Calendar.YEAR, year)
                    set(Calendar.MONTH, month)
                    set(Calendar.DAY_OF_MONTH, day)
                }
                val defaultTime = Calendar.getInstance()
                TimePickerDialog(
                    context,
                    { _, hour, minute ->
                        selectedDate.set(Calendar.HOUR_OF_DAY, hour)
                        selectedDate.set(Calendar.MINUTE, minute)
                        selectedDate.set(Calendar.SECOND, 0)
                        selectedDate.set(Calendar.MILLISECOND, 0)
                        val selectedTime = selectedDate.timeInMillis
                        if (selectedTime <= System.currentTimeMillis()) {
                            Toast.makeText(context, "Choose a future time", Toast.LENGTH_SHORT).show()
                        } else {
                            scheduledAtMillis = selectedTime
                        }
                    },
                    defaultTime.get(Calendar.HOUR_OF_DAY),
                    defaultTime.get(Calendar.MINUTE),
                    DateFormat.is24HourFormat(context)
                ).show()
            },
            now.get(Calendar.YEAR),
            now.get(Calendar.MONTH),
            now.get(Calendar.DAY_OF_MONTH)
        ).apply {
            datePicker.minDate = System.currentTimeMillis()
        }.show()
    }

    LaunchedEffect(url, headersJson) {
        analyzing = true
        try {
            val raw = withContext(Dispatchers.IO) {
                ensureVidzapPython(context)
                Python.getInstance().getModule("ytdlp_bridge").callAttr(
                    "analyze", url,
                    context.applicationInfo.nativeLibraryDir + "/libqjs.so",
                    "", "player", headersJson
                ).toString()
            }
            val json = JSONObject(raw)
            val array = json.optJSONArray("formats")
            val found = buildList {
                if (array != null) for (i in 0 until array.length()) {
                    val item = array.optJSONObject(i) ?: continue
                    val id = item.optString("format_id")
                    if (id.isBlank()) continue
                    val resolution = item.optString("resolution", "Original quality")
                    val ext = item.optString("ext", "media")
                    val size = item.optLong("filesize", 0L).takeIf { it > 0L }
                        ?.let { " · " + String.format("%.1f MB", it / 1048576.0) }.orEmpty()
                    val kind = if (item.optBoolean("separate", false)) " · merged audio" else ""
                    add(SheetDownloadFormat(id, "$resolution · $ext$kind$size", resolution.startsWith("Audio only", ignoreCase = true)))
                }
            }
            formats = found
            val preferred = context.getSharedPreferences("vidzap_settings", Context.MODE_PRIVATE)
                .getString("default_quality", "Best available") ?: "Best available"
            val preferredId = json.optString("default_format_id").takeIf { id -> id.isNotBlank() && found.any { it.id == id } }
                ?: found.firstOrNull { it.label.startsWith(preferred, true) }?.id
                ?: found.firstOrNull()?.id.orEmpty()
            selected = if (preferredId.isBlank()) emptySet() else setOf(preferredId)
            status = if (found.isEmpty()) json.optString("error",
                "No downloadable formats were exposed by this source.")
                else "Choose a quality, then tap Download."
        } catch (error: Exception) {
            status = "Couldn't inspect this video: ${error.message ?: "unknown error"}"
        } finally {
            analyzing = false
        }
    }

    ModalBottomSheet(onDismissRequest = onDismiss, shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp)) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(start = 20.dp, end = 20.dp, bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            Text("Download options", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            Text(mediaTitle, style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2)
            if (analyzing) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    CircularProgressIndicator()
                    Text(status, style = MaterialTheme.typography.bodyMedium)
                }
            } else {
                Text(status, style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text("${selected.size} format(s) selected", style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.primary)
                formats.forEach { format ->
                    Surface(
                        modifier = Modifier.fillMaxWidth().clickable {
                            selected = if (format.id in selected) selected - format.id else selected + format.id
                        },
                        shape = RoundedCornerShape(16.dp),
                        color = if (format.id in selected) MaterialTheme.colorScheme.secondaryContainer
                            else MaterialTheme.colorScheme.surfaceVariant,
                        shadowElevation = if (format.id in selected) 8.dp else 2.dp,
                        tonalElevation = 2.dp
                    ) {
                        Row(Modifier.padding(horizontal = 10.dp, vertical = 7.dp),
                            verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(checked = format.id in selected, onCheckedChange = { checked ->
                                selected = if (checked) selected + format.id else selected - format.id
                            })
                            Text(format.label, style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                }
                if (formats.any { it.id in selected && it.audioOnly }) {
                    Text("Audio output", style = MaterialTheme.typography.titleSmall)
                    listOf(
                        "original" to "Keep source format",
                        "mp3" to "Convert to MP3",
                        "m4a" to "Convert to M4A (AAC)",
                        "flac" to "Convert to FLAC",
                        "wav" to "Convert to WAV",
                        "ogg" to "Convert to OGG (Vorbis)"
                    ).forEach { (value, label) ->
                        Row(Modifier.fillMaxWidth().clickable { audioOutputFormat = value }, verticalAlignment = Alignment.CenterVertically) {
                            RadioButton(selected = audioOutputFormat == value, onClick = { audioOutputFormat = value })
                            Text(label, style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                }
                Text("Start time", style = MaterialTheme.typography.titleSmall)
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    listOf(0 to "Start now", 1 to "In 1 hour", 6 to "In 6 hours", 24 to "Tomorrow").forEach { (hours, label) ->
                        Row(
                            modifier = Modifier.fillMaxWidth().clickable {
                                startDelayHours = hours
                                scheduledAtMillis = null
                            },
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            RadioButton(
                                selected = scheduledAtMillis == null && startDelayHours == hours,
                                onClick = {
                                    startDelayHours = hours
                                    scheduledAtMillis = null
                                }
                            )
                            Text(label, style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth().clickable { chooseExactSchedule() },
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        RadioButton(
                            selected = scheduledAtMillis != null,
                            onClick = { chooseExactSchedule() }
                        )
                        Column(Modifier.padding(vertical = 6.dp)) {
                            Text(
                                scheduledAtMillis?.let {
                                    "Custom · " + SimpleDateFormat("EEE, d MMM · h:mm a", Locale.getDefault()).format(Date(it))
                                } ?: "Choose date and time",
                                style = MaterialTheme.typography.bodyMedium
                            )
                            Text(
                                "Android may defer background work to respect battery and network limits.",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                    }
                }
                Button(
                    onClick = {
                        if (selected.isEmpty() || queueing) return@Button
                        queueing = true
                        val manager = WorkManager.getInstance(context)
                        val now = System.currentTimeMillis()
                        val plannedStartAt = scheduledAtMillis
                            ?: if (startDelayHours > 0) now + TimeUnit.HOURS.toMillis(startDelayHours.toLong()) else 0L
                        val initialDelayMillis = (plannedStartAt - now).coerceAtLeast(0L)
                        selected.forEachIndexed { index, formatId ->
                            val jobDir = File(context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS),
                                "mobster_jobs/${UUID.randomUUID()}")
                            val headerFile = MediaRequestHeaders.persist(jobDir, headersJson)
                            val formatLabel = formats.firstOrNull { it.id == formatId }?.label.orEmpty()
                            val baseTitle = mediaTitle.ifBlank { "Mobster download" }
                            val jobTitle = if (selected.size > 1) "$baseTitle · $formatLabel" else baseTitle
                            val input = Data.Builder()
                                .putString(DownloadWorker.KEY_URL, url)
                                .putString(DownloadWorker.KEY_FORMAT, formatId)
                                .putString(DownloadWorker.KEY_TITLE, jobTitle)
                                .putString(DownloadWorker.KEY_JOB_DIR, jobDir.absolutePath)
                                .putLong(DownloadWorker.KEY_SCHEDULED_AT, plannedStartAt)
                            if (formats.firstOrNull { it.id == formatId }?.audioOnly == true) {
                                input.putString(DownloadWorker.KEY_AUDIO_CONVERSION, audioOutputFormat)
                            }
                            headerFile?.let { input.putString(DownloadWorker.KEY_HEADERS_FILE, it) }
                            val request = OneTimeWorkRequestBuilder<DownloadWorker>()
                                .setConstraints(DownloadWorker.networkConstraints(context))
                                .setInitialDelay(initialDelayMillis, TimeUnit.MILLISECONDS)
                                .setInputData(input.build())
                                .addTag(DownloadWorker.TAG)
                                .build()
                            DownloadTaskManager.record(context, request.id, input.build())
                            manager.enqueueUniqueWork(
                                "mobster-download-${jobDir.name}", ExistingWorkPolicy.KEEP, request
                            )
                        }
                        onDismiss()
                    },
                    enabled = selected.isNotEmpty() && !queueing,
                    modifier = Modifier.fillMaxWidth().height(54.dp),
                    shape = RoundedCornerShape(17.dp)
                ) {
                    Text(if (queueing) "Starting…" else if (selected.size > 1) "Download ${selected.size} formats" else "Download")
                }
            }
            Spacer(Modifier.height(4.dp))
        }
    }
}
