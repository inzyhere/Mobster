package com.inzyhere.universalvideoextractor

import android.content.Context
import androidx.paging.*
import androidx.room.withTransaction
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.security.MessageDigest

internal object MobsterLibraryPagingCache {
    private val io = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    val writeLock = Mutex()
    @Volatile private var app: Context? = null
    fun initialize(context: Context) { app = context.applicationContext }
    fun key(value: String): String = MessageDigest.getInstance("SHA-256").digest(value.toByteArray(Charsets.UTF_8))
        .joinToString("") { "%02x".format(java.util.Locale.ROOT, it.toInt() and 255) }
    fun scope(owner: String) = key("mobster-library-v1:" + owner)
    fun onLogout() {
        val context = app ?: return
        io.launch {
            writeLock.withLock {
                if (!java.io.File(context.noBackupFilesDir, "mobster_private_library_cache.db").exists()) return@withLock
                runCatching {
                    val db = MobsterLibraryCacheDatabase.get(context)
                    db.withTransaction { db.library().clearAllRows(); db.library().clearAllCheckpoints() }
                }
            }
        }
    }
    fun onOwnerChanged(owner: String) {
        val context = app ?: return
        io.launch {
            writeLock.withLock {
                if (MobsterSession.accountId.value != owner ||
                    !java.io.File(context.noBackupFilesDir, "mobster_private_library_cache.db").exists()) return@withLock
                val db = MobsterLibraryCacheDatabase.get(context)
                runCatching { db.withTransaction {
                    if (MobsterSession.accountId.value != owner) throw CancellationException("Account changed")
                    db.library().purgeOtherRows(scope(owner)); db.library().purgeOtherCheckpoints(scope(owner))
                } }
            }
        }
    }
}

/** True one-source Room/Paging flow for native history/saved/liked/disliked, using the existing cursor API. */
@OptIn(ExperimentalPagingApi::class)
internal class MobsterLibraryPagingRepository(
    context: Context, private val owner: String, private val kind: String,
    private val generation: Long,
    private val db: MobsterLibraryCacheDatabase = MobsterLibraryCacheDatabase.get(context),
    private val now: () -> Long = System::currentTimeMillis,
    private val remoteRevision: () -> Long = { 0L },
    private val active: () -> Boolean = { MobsterSession.accountId.value == owner &&
        MobsterSession.sessionGeneration.value == generation },
    private val fetch: suspend (String?, () -> Boolean) -> MobsterNativeLibrary.Page = { cursor, guard ->
        MobsterNativeLibrary.page(owner, kind, cursor, guard) }
) {
    private val scope = MobsterLibraryPagingCache.scope(owner)
    private val dao = db.library()
    private val limit = if (kind == "history") 500 else 5000
    init { require(kind in setOf("history", "saved", "liked", "disliked")) }
    fun current() = active()
    private fun requireCurrent() { if (!active()) throw CancellationException("Library account changed") }
    val flow = Pager(PagingConfig(pageSize = 30, prefetchDistance = 8, initialLoadSize = 50,
        enablePlaceholders = false, maxSize = 300), remoteMediator = Mediator()) {
        dao.pagingSource(scope, kind)
    }.flow

    internal fun project(entry: WatchHistoryEntry, position: Int): CachedLibraryRow {
        val reference = entry.url.takeIf { MobsterFeedRestore.publicPage(it) || MobsterCommunityMedia.isReference(it) }
        fun text(value: String, max: Int): String = (if (reference == null && entry.url.isNotEmpty())
            value.replace(entry.url, "") else value).trim().take(max)
        return CachedLibraryRow(scope, kind, MobsterLibraryPagingCache.key(entry.url), reference,
            text(entry.title, 300).ifBlank { "Video" }, MobsterFeedRestore.publicArtwork(entry.thumbnail),
            text(entry.uploader, 200), text(entry.platform, 80), entry.watchedAt, position)
    }

    internal inner class Mediator : RemoteMediator<Int, CachedLibraryRow>() {
        override suspend fun initialize(): InitializeAction = MobsterLibraryPagingCache.writeLock.withLock {
            requireCurrent()
            db.withTransaction {
                requireCurrent()
                dao.purgeOtherRows(scope); dao.purgeOtherCheckpoints(scope)
                val saved = dao.checkpoint(scope, kind)
                val age = saved?.let { now() - it.writtenAt }
                if (age != null && (age < 0 || age >= RETAIN_MS)) {
                    dao.clearRows(scope, kind); dao.clearCheckpoint(scope, kind)
                }
                requireCurrent()
                if (saved != null && age != null && age in 0 until FRESH_MS && saved.localRevision == MobsterNativeLibrary.changes.value &&
                    saved.remoteRevision == remoteRevision()) InitializeAction.SKIP_INITIAL_REFRESH
                else InitializeAction.LAUNCH_INITIAL_REFRESH
            }
        }
        override suspend fun load(loadType: LoadType, state: PagingState<Int, CachedLibraryRow>): MediatorResult {
            if (loadType == LoadType.PREPEND) return MediatorResult.Success(endOfPaginationReached = true)
            try {
                requireCurrent()
                val previous = if (loadType == LoadType.APPEND) dao.checkpoint(scope, kind) else null
                val cursor = previous?.nextCursor
                if (loadType == LoadType.APPEND && cursor == null) return MediatorResult.Success(true)
                val observed = MobsterNativeLibrary.changes.value
                val observedRemote = remoteRevision()
                val guard = { active() && MobsterNativeLibrary.changes.value == observed && remoteRevision() == observedRemote }
                val page = fetch(cursor, guard)
                if (!guard()) throw CancellationException("Library changed")
                // No cursor self-loop, and empty response ends pagination.
                val next = page.nextCursor?.takeIf { it != cursor && it.length <= 256 && page.entries.isNotEmpty() }
                var end = false
                MobsterLibraryPagingCache.writeLock.withLock {
                    db.withTransaction {
                        if (!guard()) throw CancellationException("Library changed")
                        if (loadType == LoadType.REFRESH) { dao.clearRows(scope, kind); dao.clearCheckpoint(scope, kind) }
                        val available = (limit - dao.count(scope, kind)).coerceAtLeast(0)
                        val first = (dao.lastPosition(scope, kind) ?: -1) + 1
                        dao.insertRows(page.entries.distinctBy { it.url }.take(available).mapIndexed { i, item -> project(item, first + i) })
                        end = next == null || dao.count(scope, kind) >= limit
                        // Appending never makes an old first page fresh again.
                        val stamp = previous?.writtenAt ?: now()
                        dao.saveCheckpoint(CachedLibraryCheckpoint(scope, kind, if (end) null else next, stamp,
                            previous?.localRevision ?: observed, previous?.remoteRevision ?: observedRemote))
                        if (!guard()) throw CancellationException("Library changed")
                    }
                }
                return MediatorResult.Success(end)
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) {
                if (failure is AccountError && failure.status in setOf(401, 403, 404) && active()) {
                    MobsterLibraryPagingCache.writeLock.withLock { db.withTransaction {
                        requireCurrent(); dao.clearRows(scope, kind); dao.clearCheckpoint(scope, kind)
                    } }
                }
                return MediatorResult.Error(failure)
            }
        }
    }

    suspend fun resolve(row: CachedLibraryRow): WatchHistoryEntry? {
        requireCurrent()
        if (row.scope != scope || row.kind != kind) return null
        val ref = row.reference
        if (ref != null) return WatchHistoryEntry(ref, row.title, row.artwork, row.uploader, row.platform, row.watchedAt)
        // Unknown URLs were never persisted. Resolve only this account's current entry on demand.
        val entry = MobsterNativeLibrary.lookup(owner, kind, row.entryKey) { active() }
        requireCurrent()
        return entry?.takeIf { MobsterLibraryPagingCache.key(it.url) == row.entryKey }
    }
    suspend fun removeLocal(key: String?) = MobsterLibraryPagingCache.writeLock.withLock {
        db.withTransaction {
            requireCurrent()
            if (key == null) dao.clearRows(scope, kind) else dao.remove(scope, kind, key)
            dao.clearCheckpoint(scope, kind)
            requireCurrent()
        }
    }
    companion object { const val FRESH_MS = 60_000L; const val RETAIN_MS = 7L * 24 * 3600 * 1000 }
}
