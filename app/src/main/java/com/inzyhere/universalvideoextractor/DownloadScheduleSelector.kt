package com.inzyhere.universalvideoextractor

import android.app.DatePickerDialog
import android.app.TimePickerDialog
import android.text.format.DateFormat
import android.widget.Toast
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale

/**
 * Shared local-time start selector for every Mobster download entry point.
 * null means immediate execution; a positive value is an absolute local-time
 * instant persisted with the WorkManager request for reliable re-queueing.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DownloadScheduleSelector(
    scheduledAtMillis: Long?,
    onScheduleChanged: (Long?) -> Unit,
    modifier: Modifier = Modifier
) {
    val context = LocalContext.current
    var showSchedule by remember { mutableStateOf(false) }
    var draftSchedule by remember { mutableStateOf(scheduledAtMillis) }
    fun describe(value: Long?) = value?.let {
        SimpleDateFormat("EEE, d MMM · h:mm a", Locale.getDefault()).format(Date(it))
    } ?: "Now"

    fun chooseDateAndTime() {
        val now = Calendar.getInstance()
        DatePickerDialog(
            context,
            { _, year, month, day ->
                val chosen = Calendar.getInstance().apply {
                    set(Calendar.YEAR, year)
                    set(Calendar.MONTH, month)
                    set(Calendar.DAY_OF_MONTH, day)
                }
                val defaultTime = Calendar.getInstance()
                TimePickerDialog(
                    context,
                    { _, hour, minute ->
                        chosen.set(Calendar.HOUR_OF_DAY, hour)
                        chosen.set(Calendar.MINUTE, minute)
                        chosen.set(Calendar.SECOND, 0)
                        chosen.set(Calendar.MILLISECOND, 0)
                        val timestamp = chosen.timeInMillis
                        if (timestamp <= System.currentTimeMillis()) {
                            Toast.makeText(context, "Choose a future time", Toast.LENGTH_SHORT).show()
                        } else {
                            draftSchedule = timestamp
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

    MobsterListRow(Icons.Outlined.Schedule, "Schedule download", modifier = modifier,
        subtitle = describe(scheduledAtMillis), onClick = { draftSchedule = scheduledAtMillis; showSchedule = true })
    if (showSchedule) ModalBottomSheet(onDismissRequest = { showSchedule = false },
        containerColor = MaterialTheme.colorScheme.background.copy(alpha = .98f),
        contentColor = MaterialTheme.colorScheme.onBackground,
        shape = RoundedCornerShape(topStart = 22.dp, topEnd = 22.dp)) {
        Column(Modifier.fillMaxWidth().heightIn(max = 460.dp).verticalScroll(rememberScrollState())
            .padding(horizontal = MobsterSpacing.md, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
            Text("Schedule download", style = MaterialTheme.typography.titleLarge)
            MobsterListRow(if (draftSchedule == null) Icons.Outlined.Check else Icons.Outlined.Schedule,
                "Now", onClick = { draftSchedule = null })
            MobsterListRow(Icons.Outlined.Schedule, "In 1 hour", onClick = {
                draftSchedule = System.currentTimeMillis() + 60L * 60L * 1000L
            })
            MobsterListRow(Icons.Outlined.Schedule, "In 6 hours", onClick = {
                draftSchedule = System.currentTimeMillis() + 6L * 60L * 60L * 1000L
            })
            MobsterListRow(Icons.Outlined.Schedule, "Choose date and time", onClick = { chooseDateAndTime() })
            Text("Selected · " + describe(draftSchedule), style = MaterialTheme.typography.bodyMedium)
            Text("Android may defer a download for network and battery limits. Wi-Fi only can be changed in Settings.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Button(onClick = {
                val selected = draftSchedule
                if (selected != null && selected <= System.currentTimeMillis()) {
                    Toast.makeText(context, "Choose a future time", Toast.LENGTH_SHORT).show()
                } else {
                    onScheduleChanged(selected)
                    showSchedule = false
                }
            }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp), shape = RoundedCornerShape(24.dp)) {
                Text(if (draftSchedule == null) "Start now" else "Schedule")
            }
        }
    }
}
