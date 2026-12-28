package com.inzyhere.universalvideoextractor

import android.content.Context
import androidx.work.Data
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequest
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import org.json.JSONObject
import java.io.File
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update

/**
 * WorkManager owns durable execution state. SharedPreferences stores the
 * small input snapshot because WorkInfo does not expose the original input data.
 */
object DownloadTaskManager {
    private const val META_PREFS = "mobster_download_task_metadata"
    private const val HISTORY_PREFS = "mobster_download_history"
    private const val HIDDEN_IDS = "hidden_work_ids"

    fun isHidden(context: Context, workId: java.util.UUID): Boolean =
        context.getSharedPreferences(HISTORY_PREFS, Context.MODE_PRIVATE)
            .getStringSet(HIDDEN_IDS, emptySet()).orEmpty().contains(workId.toString())

    /** Hides a terminal task from the UI without deleting its output or partial files. */
    fun hideFromHistory(context: Context, workId: java.util.UUID) {
        val prefs = context.getSharedPreferences(HISTORY_PREFS, Context.MODE_PRIVATE)
        val hidden = prefs.getStringSet(HIDDEN_IDS, emptySet()).orEmpty().toMutableSet()
        hidden.add(workId.toString())
        prefs.edit().putStringSet(HIDDEN_IDS, hidden).apply()
        context.getSharedPreferences(META_PREFS, Context.MODE_PRIVATE)
            .edit().remove(workId.toString()).apply()
        notifyControlChanged()
    }

    private val admissionLock = Any()
    private val mutableControlRevision = MutableStateFlow(0L)
    /** WorkInfo alone does not change when a Wi-Fi-blocked job's control marker changes. */
    internal val controlRevision = mutableControlRevision.asStateFlow()
    private fun notifyControlChanged() { mutableControlRevision.update { it + 1 } }

    internal fun visibleToAccount(context: Context, work: WorkInfo, account: String?): Boolean =
        dataFor(work, context).getString(DownloadWorker.KEY_NATIVE_OWNER)?.let { it == account } ?: true

    /** A repeated tap must not create another active transfer. Different formats and
     * playlist positions remain separate jobs; metadata is persisted before enqueue. */
    internal fun sameTransfer(a: Data, b: Data): Boolean =
        !a.getString(DownloadWorker.KEY_URL).isNullOrBlank() &&
            listOf(DownloadWorker.KEY_URL, DownloadWorker.KEY_FORMAT, DownloadWorker.KEY_AUDIO_CONVERSION,
                DownloadWorker.KEY_NATIVE_OWNER, DownloadWorker.KEY_OFFLINE_PLAYLIST_ID).all { key ->
                a.getString(key).orEmpty().trim() == b.getString(key).orEmpty().trim()
            } && a.getInt(DownloadWorker.KEY_OFFLINE_PLAYLIST_POSITION, 0) ==
                b.getInt(DownloadWorker.KEY_OFFLINE_PLAYLIST_POSITION, 0) &&
            a.getBoolean(DownloadWorker.KEY_PLAYLIST_MODE, false) ==
                b.getBoolean(DownloadWorker.KEY_PLAYLIST_MODE, false)

    /** Called from IO. Keep the original WorkRequest and directory on duplicate taps. */
    fun enqueue(context: Context, request: OneTimeWorkRequest, data: Data): Boolean = synchronized(admissionLock) {
        val directory = data.getString(DownloadWorker.KEY_JOB_DIR)
            ?.let { ownedJobDirectory(context, it) } ?: error("Invalid job directory")
        val manager = WorkManager.getInstance(context)
        val duplicate = manager.getWorkInfosByTag(DownloadWorker.TAG).get().any { old ->
            val existing = dataFor(old, context)
            sameTransfer(existing, data) && (!old.state.isFinished ||
                (old.outputData.getString("status") == "paused" &&
                    !isHidden(context, old.id) &&
                    existing.getString(DownloadWorker.KEY_JOB_DIR)?.let { path ->
                        ownedJobDirectory(context, path)?.let { File(it, "control").isFile &&
                            runCatching { File(it, "control").readText().trim() }.getOrNull() == "pause" }
                    } == true))
        }
        if (duplicate) {
            cleanupUnqueued(context, request.id, directory)
            return@synchronized false
        }
        try {
            record(context, request.id, data)
            manager.enqueueUniqueWork(DownloadWorker.uniqueName(directory.name),
                ExistingWorkPolicy.KEEP, request).result.get()
            true
        } catch (error: Exception) {
            // Never delete files of an admitted worker after an ambiguous enqueue result.
            if (runCatching { manager.getWorkInfoById(request.id).get() == null }.getOrDefault(false))
                cleanupUnqueued(context, request.id, directory)
            throw error
        }
    }

    fun record(context: Context, workId: java.util.UUID, data: Data) {
        val json = JSONObject()
        listOf(
            DownloadWorker.KEY_URL,
            DownloadWorker.KEY_FORMAT,
            DownloadWorker.KEY_TITLE,
            DownloadWorker.KEY_JOB_DIR,
            DownloadWorker.KEY_HEADERS_FILE,
            DownloadWorker.KEY_AUDIO_CONVERSION, DownloadWorker.KEY_NATIVE_OWNER, DownloadWorker.KEY_THUMBNAIL,
            DownloadWorker.KEY_OFFLINE_PLAYLIST_ID
        ).forEach { key -> data.getString(key)?.let { json.put(key, it) } }
        data.getInt(DownloadWorker.KEY_OFFLINE_PLAYLIST_POSITION, 0).takeIf { it > 0 }
            ?.let { json.put(DownloadWorker.KEY_OFFLINE_PLAYLIST_POSITION, it) }
        if (data.getBoolean(DownloadWorker.KEY_PLAYLIST_MODE, false)) {
            json.put(DownloadWorker.KEY_PLAYLIST_MODE, true)
        }
        data.getLong(DownloadWorker.KEY_SCHEDULED_AT, 0L)
            .takeIf { it > 0L }?.let { json.put(DownloadWorker.KEY_SCHEDULED_AT, it) }
        val persisted = context.getSharedPreferences(META_PREFS, Context.MODE_PRIVATE)
            .edit().putString(workId.toString(), json.toString()).commit()
        check(persisted) { "Could not persist download task metadata before enqueueing." }
    }

    fun dataFor(work: WorkInfo, context: Context): Data {
        if (work.progress.getString(DownloadWorker.KEY_URL) != null) return work.progress
        if (work.outputData.getString(DownloadWorker.KEY_URL) != null) return work.outputData
        // The original request input is snapshotted by record() when enqueued.
        val raw = context.getSharedPreferences(META_PREFS, Context.MODE_PRIVATE)
            .getString(work.id.toString(), null) ?: return Data.EMPTY
        val json = runCatching { JSONObject(raw) }.getOrNull() ?: return Data.EMPTY
        return Data.Builder().apply {
            listOf(
                DownloadWorker.KEY_URL,
                DownloadWorker.KEY_FORMAT,
                DownloadWorker.KEY_TITLE,
                DownloadWorker.KEY_JOB_DIR,
                DownloadWorker.KEY_HEADERS_FILE,
                DownloadWorker.KEY_AUDIO_CONVERSION, DownloadWorker.KEY_NATIVE_OWNER, DownloadWorker.KEY_THUMBNAIL,
                DownloadWorker.KEY_OFFLINE_PLAYLIST_ID
            ).forEach { key ->
                if (json.has(key)) putString(key, json.optString(key).takeIf(String::isNotEmpty))
            }
            putInt(DownloadWorker.KEY_OFFLINE_PLAYLIST_POSITION, json.optInt(DownloadWorker.KEY_OFFLINE_PLAYLIST_POSITION, 0))
            putBoolean(DownloadWorker.KEY_PLAYLIST_MODE, json.optBoolean(DownloadWorker.KEY_PLAYLIST_MODE, false))
            putLong(DownloadWorker.KEY_SCHEDULED_AT, json.optLong(DownloadWorker.KEY_SCHEDULED_AT, 0L))
        }.build()
    }

    internal fun isPaused(context: Context, work: WorkInfo): Boolean {
        if (work.outputData.getString("status") == "paused") return !isHidden(context, work.id)
        if (work.state in setOf(WorkInfo.State.RUNNING, WorkInfo.State.ENQUEUED,
                WorkInfo.State.BLOCKED, WorkInfo.State.CANCELLED)) {
            val directory = dataFor(work, context).getString(DownloadWorker.KEY_JOB_DIR)
                ?.let { ownedJobDirectory(context, it) } ?: return false
            return runCatching { File(directory, "control").readText().trim() }.getOrNull() == "pause"
        }
        return false
    }

    fun pause(context: Context, work: WorkInfo) {
        Thread { controlNow(context, work, "pause") }.start()
    }

    fun cancel(context: Context, work: WorkInfo) {
        Thread { controlNow(context, work, "cancel") }.start()
    }

    internal fun controlNow(context: Context, old: WorkInfo, command: String) {
        runCatching { synchronized(admissionLock) {
            val manager = WorkManager.getInstance(context)
            val work = manager.getWorkInfoById(old.id).get() ?: return@synchronized
            if (isHidden(context, work.id) ||
                !visibleToAccount(context, work, MobsterSession.accountId.value)) return@synchronized
            if (work.state.isFinished) {
                if (command == "cancel" && isPaused(context, work)) discardPausedNow(context, work)
                return@synchronized
            }
            val dir = dataFor(work, context).getString(DownloadWorker.KEY_JOB_DIR)
                ?.let { ownedJobDirectory(context, it) } ?: return@synchronized
            val control = File(dir, "control")
            dir.mkdirs()
            if (command == "pause" && runCatching { control.readText().trim() }.getOrNull() == "cancel")
                return@synchronized
            control.writeText(command)
            notifyControlChanged()
            // A queued pause remains durable without replacing or racing the OS.
            // If the worker starts, the marker produces a graceful paused result.
            if (command == "cancel" && work.state in setOf(WorkInfo.State.ENQUEUED, WorkInfo.State.BLOCKED)) {
                manager.cancelWorkById(work.id)
            }
            if (command == "cancel") DownloadActionReceiver.clearNotifications(context, work.id, dir.path)
        } }.onFailure { android.util.Log.w("MobsterDownload", "Could not control download", it) }
    }

    /**
     * Resolve persisted job paths only when they are direct children of one of
     * Mobster's app-owned job roots. Control-marker writes, worker restarts and
     * recursive cleanup must all enforce the same ownership boundary.
     */
    internal fun ownedJobDirectory(context: Context, path: String): File? {
        if (path.isBlank()) return null
        val canonical = runCatching { File(path).canonicalFile }.getOrNull() ?: return null
        val roots = listOfNotNull(
            context.getExternalFilesDir(android.os.Environment.DIRECTORY_DOWNLOADS),
            context.filesDir
        ).flatMap { root ->
            listOf("mobster_jobs", "vidzap_jobs").mapNotNull { directoryName ->
                runCatching { File(root, directoryName).canonicalFile }.getOrNull()
            }
        }
        return canonical.takeIf { it.parentFile in roots && it.name.isNotBlank() }
    }

    private fun ownedHeaderFile(directory: File, path: String): File? {
        val canonicalDirectory = runCatching { directory.canonicalFile }.getOrNull() ?: return null
        val canonicalHeader = runCatching { File(path).canonicalFile }.getOrNull() ?: return null
        return canonicalHeader.takeIf {
            it.parentFile == canonicalDirectory && it.name.isNotBlank()
        }
    }

    private fun deleteOwnedJobDirectory(context: Context, directory: File): Boolean {
        val canonical = ownedJobDirectory(context, directory.path) ?: return false
        return !canonical.exists() || canonical.deleteRecursively()
    }

    /** Roll back metadata and private files when a request never entered WorkManager. */
    fun cleanupUnqueued(context: Context, workId: java.util.UUID, jobDirectory: File) {
        if (!deleteOwnedJobDirectory(context, jobDirectory)) return
        context.getSharedPreferences(META_PREFS, Context.MODE_PRIVATE)
            .edit().remove(workId.toString()).commit()
    }

    fun discardPaused(context: Context, work: WorkInfo) {
        Thread { discardPausedNow(context, work) }.start()
    }

    private fun discardPausedNow(context: Context, old: WorkInfo) {
        runCatching { synchronized(admissionLock) {
            val manager = WorkManager.getInstance(context)
            val work = manager.getWorkInfoById(old.id).get() ?: return@synchronized
            if (!work.state.isFinished || !isPaused(context, work) || isHidden(context, work.id) ||
                !visibleToAccount(context, work, MobsterSession.accountId.value))
                return@synchronized
            val data = dataFor(work, context)
            val directory = data.getString(DownloadWorker.KEY_JOB_DIR)
                ?.let { ownedJobDirectory(context, it) } ?: return@synchronized
            if (manager.getWorkInfosByTag(DownloadWorker.TAG).get().any { other ->
                !other.state.isFinished &&
                    dataFor(other, context).getString(DownloadWorker.KEY_JOB_DIR) == directory.path
            }) return@synchronized
            val headerPath = data.getString(DownloadWorker.KEY_HEADERS_FILE)
            if (headerPath != null) {
                val header = ownedHeaderFile(directory, headerPath) ?: return@synchronized
                MediaRequestHeaders.deletePersisted(header)
            }
            if (!deleteOwnedJobDirectory(context, directory)) return@synchronized
            DownloadActionReceiver.clearNotifications(context, work.id, directory.path)
            hideFromHistory(context, work.id)
        } }.onFailure { android.util.Log.w("MobsterDownload", "Could not discard paused download", it) }
    }

    /** Resume only the current terminal attempt. Do not REPLACE a running worker. */
    fun resume(context: Context, work: WorkInfo) {
        Thread { resumeNow(context, work) }.start()
    }

    internal fun resumeNow(context: Context, work: WorkInfo) {
        runCatching { synchronized(admissionLock) {
                val manager = WorkManager.getInstance(context)
                val fresh = manager.getWorkInfoById(work.id).get() ?: return@synchronized
                if (!visibleToAccount(context, fresh, MobsterSession.accountId.value)) return@synchronized
                val data = dataFor(fresh, context)
                val dir = data.getString(DownloadWorker.KEY_JOB_DIR)?.let { ownedJobDirectory(context, it) }
                    ?: return@synchronized
                val control = File(dir, "control")
                if (fresh.state == WorkInfo.State.ENQUEUED || fresh.state == WorkInfo.State.RUNNING || fresh.state == WorkInfo.State.BLOCKED) {
                    if (runCatching { control.readText().trim() }.getOrNull() == "pause" && control.delete()) {
                        notifyControlChanged()
                    }
                    return@synchronized
                }
                val paused = fresh.outputData.getString("status") == "paused"
                val retryable = fresh.state == WorkInfo.State.FAILED || fresh.state == WorkInfo.State.CANCELLED ||
                    fresh.outputData.getString("status") == "cancelled"
                if ((!paused && !retryable) || isHidden(context, fresh.id)) return@synchronized
                val existing = manager.getWorkInfosByTag(DownloadWorker.TAG).get()
                if (existing.any { other -> !other.state.isFinished &&
                        dataFor(other, context).getString(DownloadWorker.KEY_JOB_DIR) == dir.path })
                    return@synchronized
                val headerPath = data.getString(DownloadWorker.KEY_HEADERS_FILE)
                if (headerPath != null && ownedHeaderFile(dir, headerPath) == null) return@synchronized
                val request = requestFor(context, data)
                // Remove a user pause/cancel only when we've chosen to start a new attempt.
                val oldCommand = runCatching { control.readText() }.getOrNull()
                control.delete()
                notifyControlChanged()
                try {
                    record(context, request.id, data)
                    manager.enqueueUniqueWork(DownloadWorker.uniqueName(dir.name), ExistingWorkPolicy.KEEP, request).result.get()
                    val admitted = manager.getWorkInfoById(request.id).get() != null
                    if (admitted) {
                        hideFromHistory(context, fresh.id)
                        DownloadActionReceiver.clearNotifications(context, fresh.id, dir.path)
                    } else if (oldCommand != null) {
                        control.writeText(oldCommand)
                        notifyControlChanged()
                    }
                } catch (error: Exception) {
                    if (runCatching { manager.getWorkInfoById(request.id).get() == null }.getOrDefault(false)) {
                        if (oldCommand != null) {
                            control.writeText(oldCommand)
                            notifyControlChanged()
                        }
                        context.getSharedPreferences(META_PREFS, Context.MODE_PRIVATE).edit()
                            .remove(request.id.toString()).apply()
                    }
                    throw error
                }
            } }.onFailure { android.util.Log.w("MobsterDownload", "Could not resume download", it) }
    }

    private fun requestFor(context: Context, data: Data, id: java.util.UUID? = null): OneTimeWorkRequest {
        val remaining = (data.getLong(DownloadWorker.KEY_SCHEDULED_AT, 0L) - System.currentTimeMillis()).coerceAtLeast(0L)
        return OneTimeWorkRequestBuilder<DownloadWorker>()
            .setConstraints(DownloadWorker.networkConstraints(context))
            .setInitialDelay(remaining, TimeUnit.MILLISECONDS)
            .setInputData(data)
            .addTag(DownloadWorker.TAG)
            .apply {
                id?.let { setId(it) }
                NativeMusicDownload.taskTag(data.getString(DownloadWorker.KEY_NATIVE_OWNER),
                    data.getString(DownloadWorker.KEY_URL))?.let { addTag(it) }
            }.build()
    }

    /** Update existing constraints in place; replacing a queued request races OS dispatch. */
    fun restartQueued(context: Context, work: WorkInfo) {
        Thread {
            runCatching { synchronized(admissionLock) {
                val manager = WorkManager.getInstance(context)
                val fresh = manager.getWorkInfoById(work.id).get() ?: return@synchronized
                if (fresh.state != WorkInfo.State.ENQUEUED || isHidden(context, fresh.id)) return@synchronized
                if (!visibleToAccount(context, fresh, MobsterSession.accountId.value)) return@synchronized
                val data = dataFor(fresh, context)
                val dir = data.getString(DownloadWorker.KEY_JOB_DIR)?.let { ownedJobDirectory(context, it) }
                    ?: return@synchronized
                val control = File(dir, "control")
                if (runCatching { control.readText().trim() }.getOrNull() in setOf("pause", "cancel")) return@synchronized
                manager.updateWork(requestFor(context, data, fresh.id)).get()
            } }.onFailure { android.util.Log.w("MobsterDownload", "Could not update queued download", it) }
        }.start()
    }

    fun pauseAll(context: Context, works: List<WorkInfo>) =
        works.filter {
            it.state == WorkInfo.State.RUNNING ||
                it.state == WorkInfo.State.ENQUEUED ||
                it.state == WorkInfo.State.BLOCKED
        }.forEach { pause(context, it) }

    fun resumeAll(context: Context, works: List<WorkInfo>) =
        works.filter { isPaused(context, it) }.forEach { resume(context, it) }

    fun cancelAll(context: Context, works: List<WorkInfo>) =
        works.filter {
            it.state == WorkInfo.State.RUNNING ||
                it.state == WorkInfo.State.ENQUEUED ||
                it.state == WorkInfo.State.BLOCKED
        }.forEach { cancel(context, it) }
}
