package com.inzyhere.universalvideoextractor

import android.content.Context
import androidx.work.Data
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import java.io.File

/**
 * WorkManager is the durable task database. This coordinator only translates
 * task-manager actions into cooperative worker commands and WorkManager state
 * transitions; it deliberately does not maintain a competing task database.
 */
object DownloadTaskManager {
    fun dataFor(work: WorkInfo): Data = when {
        work.progress.getString(DownloadWorker.KEY_URL) != null -> work.progress
        work.outputData.getString(DownloadWorker.KEY_URL) != null -> work.outputData
        else -> work.inputData
    }

    fun pause(context: Context, work: WorkInfo) {
        if (work.state != WorkInfo.State.RUNNING && work.state != WorkInfo.State.ENQUEUED) return
        val dir = dataFor(work).getString(DownloadWorker.KEY_JOB_DIR) ?: return
        runCatching { File(dir).mkdirs(); File(dir, "control").writeText("pause") }
    }

    fun cancel(context: Context, work: WorkInfo) {
        val dir = dataFor(work).getString(DownloadWorker.KEY_JOB_DIR)
        if (!dir.isNullOrBlank()) {
            runCatching { File(dir).mkdirs(); File(dir, "control").writeText("cancel") }
        }
        if (work.state != WorkInfo.State.RUNNING) {
            WorkManager.getInstance(context).cancelWorkById(work.id)
        }
    }

    fun resume(context: Context, work: WorkInfo) {
        val data = dataFor(work)
        val dir = data.getString(DownloadWorker.KEY_JOB_DIR) ?: return
        val control = File(dir, "control")
        // A queued worker may not have started yet. Clearing its pause marker
        // resumes the existing durable WorkManager request without duplicating it.
        if (work.state == WorkInfo.State.ENQUEUED) {
            if (runCatching { control.readText().trim() }.getOrNull() == "pause") control.delete()
            return
        }
        val paused = work.state == WorkInfo.State.SUCCEEDED &&
            work.outputData.getString("status") == "paused"
        val retryable = work.state == WorkInfo.State.FAILED ||
            work.state == WorkInfo.State.CANCELLED ||
            work.outputData.getString("status") == "cancelled"
        if (!paused && !retryable) return
        control.delete()
        val request = OneTimeWorkRequestBuilder<DownloadWorker>()
            .setConstraints(DownloadWorker.networkConstraints())
            .setInputData(Data.Builder()
                .putString(DownloadWorker.KEY_URL, data.getString(DownloadWorker.KEY_URL))
                .putString(DownloadWorker.KEY_FORMAT, data.getString(DownloadWorker.KEY_FORMAT))
                .putString(DownloadWorker.KEY_TITLE, data.getString(DownloadWorker.KEY_TITLE))
                .putString(DownloadWorker.KEY_JOB_DIR, dir)
                .putString(DownloadWorker.KEY_HEADERS_FILE, data.getString(DownloadWorker.KEY_HEADERS_FILE))
                .build())
            .addTag(DownloadWorker.TAG)
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork(
            DownloadWorker.uniqueName(File(dir).name), ExistingWorkPolicy.REPLACE, request
        )
    }

    fun pauseAll(context: Context, works: List<WorkInfo>) =
        works.filter { it.state == WorkInfo.State.RUNNING || it.state == WorkInfo.State.ENQUEUED }
            .forEach { pause(context, it) }

    fun resumeAll(context: Context, works: List<WorkInfo>) =
        works.filter {
            (it.state == WorkInfo.State.SUCCEEDED && it.outputData.getString("status") == "paused") ||
                (it.state == WorkInfo.State.ENQUEUED &&
                    runCatching { File(dataFor(it).getString(DownloadWorker.KEY_JOB_DIR) ?: "", "control").readText().trim() }
                        .getOrNull() == "pause")
        }.forEach { resume(context, it) }

    fun cancelAll(context: Context, works: List<WorkInfo>) =
        works.filter { it.state == WorkInfo.State.RUNNING || it.state == WorkInfo.State.ENQUEUED }
            .forEach { cancel(context, it) }
}
