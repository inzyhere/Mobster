package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.ConnectivityManager
import android.util.AtomicFile
import androidx.room.withTransaction
import androidx.work.*
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject
import java.io.File
import java.util.UUID
import java.util.concurrent.TimeUnit

/** Only explicit, idempotent PUT/REMOVE/CLEAR requests may survive process death.
 * Binding is no-backup, scoped to the restored session and API origin. */
internal object MobsterLibraryOutbox {
    private const val WORK = "mobster-library-outbox"
    private const val PERIODIC = "mobster-library-outbox-reconcile"
    private const val MAX_ROWS = 1000
    private val failureMessage = kotlinx.coroutines.flow.MutableStateFlow<String?>(null)
    val failures = failureMessage.asStateFlow()
    internal const val MAX_AGE = 7L * 24 * 3600 * 1000
    private val io = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val dbLock = Mutex()
    private lateinit var app: Context
    private lateinit var bindingFile: AtomicFile
    private data class Binding(val owner: String, val token: String, val enabled: Boolean, val socialEnabled: Boolean = false) {
        val scope: String get() = MobsterLibraryPagingCache.key("library-outbox-v1:" + BuildConfig.MOBSTER_ACCOUNT_API_URL + ":" + owner + ":" + token)
    }
    @Volatile private var binding: Binding? = null

    @Synchronized fun initialize(context: Context) {
        app = context.applicationContext
        bindingFile = AtomicFile(File(app.noBackupFilesDir, "mobster_library_outbox_binding"))
        MobsterSocialOutbox.initialize(app)
    }
    @Synchronized private fun save(value: Binding) {
        val bytes = JSONObject().put("owner", value.owner).put("token", value.token)
            .put("origin", BuildConfig.MOBSTER_ACCOUNT_API_URL).put("enabled", value.enabled)
            .put("socialEnabled",value.socialEnabled)
            .toString().toByteArray(Charsets.UTF_8)
        val stream = bindingFile.startWrite()
        try { stream.write(bytes); bindingFile.finishWrite(stream) }
        catch (e: Exception) { bindingFile.failWrite(stream); throw e }
        binding = value
    }
    @Synchronized fun restore(owner: String) {
        if (!::app.isInitialized) return
        val old = runCatching {
            val json = JSONObject(bindingFile.readFully().toString(Charsets.UTF_8))
            require(json.getString("origin") == BuildConfig.MOBSTER_ACCOUNT_API_URL && json.getString("owner") == owner)
            Binding(owner, UUID.fromString(json.getString("token")).toString(), json.optBoolean("enabled"),json.optBoolean("socialEnabled"))
        }.getOrNull()
        if (old != null) binding = old else resetFor(owner)
        schedule()
    }
    @Synchronized fun resetFor(owner: String) {
        if (!::app.isInitialized) return
        binding = null
        failureMessage.value = null
        MobsterSocialOutbox.clearStatus()
        bindingFile.delete()
        runCatching { save(Binding(owner, UUID.randomUUID().toString(), false)) }
        purge()
        schedule()
    }
    @Synchronized fun forget() {
        binding = null
        failureMessage.value = null
        MobsterSocialOutbox.clearStatus()
        if (!::app.isInitialized) return
        bindingFile.delete()
        purge()
    }
    fun dismissFailure() { failureMessage.value = null }
    private fun purge() {
        MobsterSocialOutbox.purge { binding?.scope }
        io.launch {
            dbLock.withLock {
                if (!File(app.noBackupFilesDir, "mobster_library_outbox.db").exists()) return@withLock
                runCatching {
                    val dao = MobsterLibraryOutboxDatabase.get(app).outbox()
                    val active = binding
                    if (active == null) dao.clear() else dao.purgeOther(active.scope)
                }
            }
        }
    }
    @Synchronized fun observeCapability(owner: String, generation: Long, enabled: Boolean, socialEnabled:Boolean=false) {
        val current = binding ?: return
        if (current.owner != owner || MobsterSession.accountId.value != owner ||
            MobsterSession.sessionGeneration.value != generation || (current.enabled == enabled && current.socialEnabled == (enabled && socialEnabled))) return
        runCatching { save(current.copy(enabled = enabled,socialEnabled = enabled && socialEnabled)) }
        if (binding?.enabled == true) schedule()
    }
    private fun scopeFor(owner: String, generation: Long): String? =
        binding?.takeIf { it.owner == owner && MobsterSession.accountId.value == owner &&
            MobsterSession.sessionGeneration.value == generation }?.scope

    internal fun socialScope(owner:String,generation:Long)=scopeFor(owner,generation)
    internal fun socialEnabled(owner:String,generation:Long)=scopeFor(owner,generation)!=null && binding?.socialEnabled==true
    internal fun scheduleSocial()=schedule()

    internal fun safePayload(kind: String, body: JSONObject): JSONObject? {
        if (kind !in setOf("history", "saved", "liked", "disliked")) return null
        val action = body.optString("action")
        if (action == "clear") return JSONObject().put("action", "clear")
        if (action !in setOf("put", "remove")) return null
        val url = body.optString("url")
        if (!MobsterFeedRestore.publicPage(url) && !MobsterCommunityMedia.isReference(url)) return null
        val result = JSONObject().put("action", action).put("url", url)
        if (action == "put") {
            result.put("title", safeText(body.optString("title"), 300).ifBlank { "Video" })
                .put("uploader", safeText(body.optString("uploader"), 200))
                .put("platform", safeText(body.optString("platform"), 80))
                .put("thumbnail", MobsterFeedRestore.publicArtwork(body.optString("thumbnail")))
        }
        return result
    }
    private fun safeText(value: String, max: Int) = value
        .replace(Regex("(?i)https?://\\S+"), "").replace(Regex("[\\p{Cc}]"), "").trim().take(max)

    suspend fun refreshCapability(owner: String, generation: Long) {
        val scope = scopeFor(owner, generation) ?: return
        if (binding?.enabled == true && binding?.socialEnabled == true) return
        val guard = { scopeFor(owner, generation) == scope }
        try {
            val response = MobsterSession.authenticated("GET", "/me/library/history?limit=1",
                expectedId = owner, requestGuard = guard)
            if (guard()) observeCapability(owner, generation, response.optBoolean("mutationReceiptsEnabled"),response.optBoolean("socialMutationReceiptsEnabled"))
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { /* No response cannot authorize durable replay. */ }
    }

    /** Called under the native library serial writer mutex. Return true only after durable insert. */
    suspend fun persist(owner:String,generation:Long,kind:String,body:JSONObject):Boolean =
        persistWithId(owner,generation,kind,body)!=null

    internal fun networkKnownUnavailable():Boolean = ::app.isInitialized && runCatching {
        app.getSystemService(ConnectivityManager::class.java)?.activeNetwork==null
    }.getOrDefault(false)

    suspend fun persistWithId(owner: String, generation: Long, kind: String, body: JSONObject): String? {
        if (!::app.isInitialized || binding?.enabled != true) return null
        val scope = scopeFor(owner, generation) ?: throw CancellationException("Library session changed")
        val safe = safePayload(kind, body) ?: return null
        val mutationId=UUID.randomUUID().toString()
        dbLock.withLock {
            val db = MobsterLibraryOutboxDatabase.get(app)
            db.withTransaction {
                if (scopeFor(owner, generation) != scope) throw CancellationException("Library session changed")
                val dao = db.outbox()
                dao.purgeOther(scope)
                check(dao.count(scope) < MAX_ROWS) { "Library sync queue is full" }
                dao.insert(LibraryOutboxRow(scope = scope, mutationId = mutationId,
                    kind = kind, payload = safe.toString(), createdAt = System.currentTimeMillis()))
                if (scopeFor(owner, generation) != scope) throw CancellationException("Library session changed")
            }
        }
        schedule()
        return mutationId
    }

    /** Called under the same serial writer mutex. A later non-durable write cannot overtake queued writes. */
    suspend fun drain(owner:String,generation:Long,limit:Int=32,
                      onReceipt:(String,JSONObject)->Unit={_,_->},
                      onRejected:(String,Exception)->Unit={_,_->}):Boolean {
        if (!::app.isInitialized) return true
        val scope = scopeFor(owner, generation) ?: return true
        if (!File(app.noBackupFilesDir, "mobster_library_outbox.db").exists()) return true
        val dao = MobsterLibraryOutboxDatabase.get(app).outbox()
        val active = { scopeFor(owner, generation) == scope }
        repeat(limit) {
            if (!active()) return true
            val row = dao.first(scope) ?: return true
            val age = System.currentTimeMillis() - row.createdAt
            if (age !in 0 until MAX_AGE) {
                if (active()) {
                    dao.delete(scope, row.mutationId)
                    if (active()) {
                        failureMessage.value = "An offline library change expired. Apply it again."
                        onRejected(row.mutationId,IllegalStateException("Library change expired"))
                    }
                }
                return@repeat
            }
            if (binding?.enabled != true) return false
            val payload = JSONObject(row.payload)
            if (safePayload(row.kind, payload)?.toString() != payload.toString()) return false
            val receipt=try {
                MobsterNativeLibrary.replay(owner, row.kind, payload, row.mutationId, active)
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: AccountError) {
                if (!active()) return true
                // Disabled/429/network/auth failures retain the same ID for later retry.
                if (failure.status !in setOf(400, 404, 409, 422)) return false
                if (failure.code == "stale_push_request") return false
                dao.delete(scope, row.mutationId)
                if (active()) {
                    failureMessage.value = "An offline library change was rejected. Apply it again."
                    onRejected(row.mutationId,failure)
                }
                return@repeat
            } catch (_: Exception) { return false }
            if (!active()) return true
            dao.delete(scope, row.mutationId)
            if(active()) onReceipt(row.mutationId,receipt)
        }
        return dao.first(scope) == null
    }
    private fun schedule() {
        if (!::app.isInitialized) return
        runCatching {
            val manager = WorkManager.getInstance(app)
            val online = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()
            manager.enqueueUniqueWork(WORK, ExistingWorkPolicy.KEEP,
                OneTimeWorkRequestBuilder<MobsterLibraryOutboxWorker>().setConstraints(online)
                    .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS).build())
            if (binding?.enabled == true) manager.enqueueUniquePeriodicWork(PERIODIC, ExistingPeriodicWorkPolicy.KEEP,
                PeriodicWorkRequestBuilder<MobsterLibraryOutboxWorker>(15, TimeUnit.MINUTES).setConstraints(online).build())
        }
    }
}

class MobsterLibraryOutboxWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val owner = MobsterSession.accountId.value ?: return Result.success()
        val generation = MobsterSession.sessionGeneration.value
        return try {
            MobsterLibraryOutbox.refreshCapability(owner, generation)
            val libraryDone=MobsterNativeLibrary.drainOutbox(owner,generation)
            val socialDone=MobsterSocialOutbox.drain(owner,generation)
            if(libraryDone && socialDone) Result.success() else Result.retry()
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { Result.retry() }
    }
}
