package com.inzyhere.universalvideoextractor

import android.content.Context
import androidx.room.withTransaction
import com.inzyhere.universalvideoextractor.data.local.FeedCheckpoint
import com.inzyhere.universalvideoextractor.data.local.FeedEntity
import com.inzyhere.universalvideoextractor.data.local.FeedMembership
import com.inzyhere.universalvideoextractor.data.local.MobsterCacheDatabase
import com.inzyhere.universalvideoextractor.data.local.FeedMetadataStore
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/** P1 first vertical slice: replace the old JSON checkpoint with an atomic,
 * normalized Room checkpoint. Hydration and persistence are off the UI thread.
 * Current mixed-feed ranking/player ownership keeps its existing contracts. */
internal class MobsterNormalizedFeedStore(
    context: Context, nativeOwner: String?, legacyOwner: String?,
    private val database: (() -> FeedMetadataStore)? = null,
    private val stillCurrent: () -> Boolean
) : MobsterFeedCheckpointStore {
    private val app = context.applicationContext
    private val owner = MobsterFeedDiskStore.scope(nativeOwner, legacyOwner)
    private val legacy by lazy { MobsterFeedDiskStore(app, nativeOwner, legacyOwner, stillCurrent) }
    private val db by lazy { database?.invoke() ?: MobsterCacheDatabase.get(app) }
    private val snapshots = mutableMapOf<String, MobsterFeedDiskStore.Snapshot>()
    private val revisions = mutableMapOf<String, Long>()
    private val lock = Any()
    @Volatile private var legacyOnly = false
    @Volatile private var prepared = false
    override val maxRows: Int get() = if (legacyOnly) MobsterFeedDiskStore.MAX_ROWS else MAX_ROWS

    override suspend fun prepare(): Unit = withContext(Dispatchers.IO) {
        writerLock.withLock {
            if (prepared || !stillCurrent()) return@withLock
            try {
                val restored = db.metadataRoom.withTransaction {
                    checkCurrent()
                    val dao = db.feed()
                    dao.purgeOtherMembership(owner)
                    dao.purgeOtherCheckpoints(owner)
                    dao.purgeOtherEntities(owner)
                    val output = mutableMapOf<String, MobsterFeedDiskStore.Snapshot>()
                    for (surface in SURFACES) {
                        val checkpoint = dao.checkpoint(owner, surface)
                        if (checkpoint != null) {
                            val age = MobsterFeedCacheAge.state(System.currentTimeMillis(), checkpoint.writtenAt, surface)
                            if (age == MobsterFeedCacheAge.State.EXPIRED) {
                                dao.removeMembership(owner, surface)
                                dao.removeCheckpoint(owner, surface)
                            } else {
                                val rows = dao.rows(owner, surface).map { it.row() }.take(MAX_ROWS)
                                    .mapNotNull { MobsterFeedDiskStore.sanitize(surface, it) }
                                val anchor = rows.firstOrNull { MobsterFeedIdentity.key(it.key) == checkpoint.anchor }?.key
                                if (rows.isNotEmpty()) output[surface] = MobsterFeedDiskStore.Snapshot(
                                    rows, anchor, if (anchor == null) 0 else checkpoint.offset, checkpoint.page,
                                    age == MobsterFeedCacheAge.State.STALE, checkpoint.writtenAt)
                            }
                        } else {
                            // One-way migration: the old cache is read only when
                            // no Room record exists; retain its actual timestamp.
                            legacy.read(surface)?.let { old ->
                                if (old.writtenAt > 0) {
                                    persist(surface, old)
                                    output[surface] = old
                                }
                            }
                        }
                    }
                    dao.pruneOrphans(owner)
                    checkCurrent()
                    output
                }
                if (stillCurrent()) {
                    synchronized(lock) { snapshots.putAll(restored) }
                    // Delete only after the Room transaction committed.
                    for (surface in restored.keys) legacy.clear(surface)
                    prepared = true
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) {
                if (stillCurrent()) {
                    // No destructive database reset or double-writing. Degrade to
                    // the previous cache for this session if the new DB is unavailable.
                    legacyOnly = true
                    synchronized(lock) {
                        for (surface in SURFACES) legacy.read(surface)?.let { snapshots[surface] = it }
                    }
                    prepared = true
                }
            }
        }
    }

    override fun read(surface: String): MobsterFeedDiskStore.Snapshot? = synchronized(lock) {
        if (!prepared || !stillCurrent() || surface !in SURFACES) return@synchronized null
        val snapshot = snapshots[surface] ?: run {
            report(surface, MobsterFeedMetrics.Metric.DISK_CACHE_MISS)
            return@synchronized null
        }
        val age = MobsterFeedCacheAge.state(System.currentTimeMillis(), snapshot.writtenAt, surface)
        if (age == MobsterFeedCacheAge.State.EXPIRED) {
            report(surface, MobsterFeedMetrics.Metric.DISK_CACHE_MISS)
            return@synchronized null
        }
        report(surface, MobsterFeedMetrics.Metric.DISK_CACHE_HIT)
        if (age == MobsterFeedCacheAge.State.STALE) report(surface, MobsterFeedMetrics.Metric.STALE_SERVED)
        snapshot.copy(isStale = age == MobsterFeedCacheAge.State.STALE)
    }

    override fun write(surface: String, snapshot: MobsterFeedDiskStore.Snapshot) {
        if (!prepared || !stillCurrent() || surface !in SURFACES) return
        val rows = MobsterFeedRestore.window(snapshot.rows.mapNotNull { MobsterFeedDiskStore.sanitize(surface, it) }
            .distinctBy { MobsterFeedIdentity.key(it.key) }, snapshot.anchor, maxRows) { it.key }
        if (rows.isEmpty()) return
        val saved: MobsterFeedDiskStore.Snapshot
        val revision: Long
        synchronized(lock) {
            val old = snapshots[surface]
            val now = System.currentTimeMillis()
            val timestamp = when {
                snapshot.isStale || old?.rows == rows -> old?.writtenAt ?: snapshot.writtenAt
                else -> now
            }
            if (timestamp <= 0 || timestamp > now) return
            val anchor = snapshot.anchor?.takeIf { key -> rows.any { it.key == key } }
            saved = snapshot.copy(rows = rows, anchor = anchor, offset = if (anchor == null) 0 else snapshot.offset,
                writtenAt = timestamp)
            if (old == saved) return
            snapshots[surface] = saved
            revision = (revisions[surface] ?: 0) + 1
            revisions[surface] = revision
        }
        writer.launch {
            writerLock.withLock {
                if (!current(surface, revision)) return@withLock
                try {
                    if (legacyOnly) legacy.write(surface, saved)
                    else db.metadataRoom.withTransaction { checkCurrent(); persist(surface, saved); checkCurrent() }
                } catch (cancelled: CancellationException) { throw cancelled }
                catch (_: Exception) { /* In-memory snapshot remains useful; no fake durable success. */ }
            }
        }
    }

    override fun clear(surface: String) {
        if (!prepared || !stillCurrent() || surface !in SURFACES) return
        val revision = synchronized(lock) {
            snapshots.remove(surface)
            ((revisions[surface] ?: 0) + 1).also { revisions[surface] = it }
        }
        writer.launch {
            writerLock.withLock {
                if (!current(surface, revision)) return@withLock
                try {
                    if (legacyOnly) legacy.clear(surface)
                    else db.metadataRoom.withTransaction {
                        checkCurrent()
                        db.feed().removeMembership(owner, surface)
                        db.feed().removeCheckpoint(owner, surface)
                        db.feed().pruneOrphans(owner)
                        checkCurrent()
                    }
                } catch (cancelled: CancellationException) { throw cancelled }
                catch (_: Exception) { /* Never retry under a different account. */ }
            }
        }
    }

    private fun report(surface: String, metric: MobsterFeedMetrics.Metric) {
        runCatching { MobsterFeedMetrics.record(MobsterFeedMetrics.surface(surface), metric, 1) }
    }

    private fun current(surface: String, revision: Long): Boolean =
        stillCurrent() && synchronized(lock) { revisions[surface] == revision }

    private fun checkCurrent() {
        if (!stillCurrent()) throw CancellationException("Cache scope changed")
    }

    /** Caller owns writerLock and the Room transaction. */
    private suspend fun persist(surface: String, snapshot: MobsterFeedDiskStore.Snapshot) {
        val dao = db.feed()
        val rows = snapshot.rows.take(MAX_ROWS)
        if (rows.isEmpty()) return
        val entities = rows.map { row -> FeedEntity(owner, MobsterFeedIdentity.key(row.key), row.key,
            row.title, row.creator, row.platform, row.artwork, row.duration, row.width, row.height) }
            .distinctBy { it.identity }
        val previous = dao.existing(owner, entities.map { it.identity }).associateBy { it.identity }
        dao.upsertEntities(entities.map { entity ->
            val old = previous[entity.identity]
            if (old == null) entity else entity.copy(
                width = entity.width.takeIf { it > 0 } ?: old.width,
                height = entity.height.takeIf { it > 0 } ?: old.height,
                duration = entity.duration.takeIf { it > 0 } ?: old.duration)
        })
        dao.removeMembership(owner, surface)
        dao.upsertMembership(entities.mapIndexed { index, entity ->
            FeedMembership(owner, surface, entity.identity, index, entity.reference)
        })
        dao.upsertCheckpoint(FeedCheckpoint(owner, surface, snapshot.anchor?.let(MobsterFeedIdentity::key),
            snapshot.offset.coerceIn(0, 100_000), snapshot.page.coerceIn(0, MobsterFeedDiskStore.MAX_PAGE), snapshot.writtenAt))
        dao.pruneOrphans(owner)
    }

    private fun FeedEntity.row() = MobsterFeedDiskStore.Row(reference,title,creator,platform,artwork,duration,width,height)

    private companion object {
        val SURFACES = setOf("home", "shorts", "music") // Live remains ephemeral.
        const val MAX_ROWS = 512
        val writer = CoroutineScope(SupervisorJob() + Dispatchers.IO.limitedParallelism(1))
        val writerLock = Mutex()
    }
}
