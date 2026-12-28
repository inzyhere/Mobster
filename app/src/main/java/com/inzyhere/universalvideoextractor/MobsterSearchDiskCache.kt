package com.inzyhere.universalvideoextractor

import android.content.Context
import androidx.room.withTransaction
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** Cache presentation only; every submitted search must still call global discovery.
 * Never persist a query string, provider continuation, ranking token or signed URL. */
internal object MobsterSearchDiskCache {
    val writes=Mutex()
    private val io=CoroutineScope(SupervisorJob()+Dispatchers.IO)
    @Volatile private var app:Context?=null
    private val epoch=java.util.concurrent.atomic.AtomicLong(0L)
    @Volatile private var pendingClear=false
    fun generation()=epoch.get()
    fun current(expected:Long)=!pendingClear && epoch.get()==expected
    fun invalidateAll() {
        val version=epoch.incrementAndGet()
        MobsterWarmSurfaceCache.memory.clear()
        val context=app ?: return
        pendingClear=true
        io.launch { writes.withLock {
            try {
                if(java.io.File(context.noBackupFilesDir,"mobster_indexed_search_cache.db").exists()) {
                    val db=MobsterSearchCacheDatabase.get(context)
                    db.withTransaction { db.search().clearAllRows(); db.search().clearAllCheckpoints() }
                }
                if(epoch.get()==version) pendingClear=false
            } catch(_:Exception) { /* Fail closed: hide old cache until a later successful purge. */ }
        } }
    }
    fun initialize(context:Context) { app=context.applicationContext }
    fun scope(owner:String)=MobsterLibraryPagingCache.key("indexed-search-v1:"+owner)
    fun purge(owner:String?) {
        val context=app ?: return
        io.launch { writes.withLock {
            if(MobsterSession.accountId.value!=owner || !java.io.File(context.noBackupFilesDir,"mobster_indexed_search_cache.db").exists()) return@withLock
            runCatching {
                val db=MobsterSearchCacheDatabase.get(context)
                db.withTransaction {
                    if(MobsterSession.accountId.value!=owner) throw CancellationException("Search account changed")
                    val dao=db.search()
                    if(owner==null) { dao.clearAllRows(); dao.clearAllCheckpoints() }
                    else { dao.purgeOtherRows(scope(owner)); dao.purgeOtherCheckpoints(scope(owner)) }
                    if(MobsterSession.accountId.value!=owner) throw CancellationException("Search account changed")
                }
            }
        } }
    }
}

internal class MobsterSearchDiskRepository(context:Context,ownerScope:String, digest:String,
    private val db:MobsterSearchCacheDatabase=MobsterSearchCacheDatabase.get(context),
    private val now:()->Long=System::currentTimeMillis,
    private val active:()->Boolean) {
    private val scope=MobsterSearchDiskCache.scope(ownerScope)
    private val key=MobsterLibraryPagingCache.key(scope+":"+digest)
    private val dao=db.search()
    private val epoch=MobsterSearchDiskCache.generation()
    init { require(digest.matches(Regex("[0-9a-f]{64}"))) }
    private fun requireCurrent() { if(!active() || !MobsterSearchDiskCache.current(epoch)) throw CancellationException("Search changed") }

    suspend fun read():List<MobsterSearchSnapshot.Row> = MobsterSearchDiskCache.writes.withLock { db.withTransaction {
        requireCurrent()
        dao.purgeOtherRows(scope); dao.purgeOtherCheckpoints(scope)
        val checkpoint=dao.checkpoint(scope,key) ?: return@withTransaction emptyList()
        if(now()-checkpoint.writtenAt !in 0 until RETAIN_MS) {
            dao.clearRows(scope,key); dao.clearCheckpoint(scope,key); return@withTransaction emptyList()
        }
        val rows=dao.rows(scope,key).filter { MobsterFeedRestore.publicPage(it.url) }.map {
            MobsterSearchSnapshot.Row(it.id,it.title,it.url,it.domain,MobsterFeedRestore.publicArtwork(it.artwork),
                it.creator,it.duration,it.publishedAt)
        }
        requireCurrent()
        rows
    } }

    suspend fun save(payload:String,refresh:Boolean) = MobsterSearchDiskCache.writes.withLock { db.withTransaction {
        requireCurrent()
        dao.purgeOtherRows(scope); dao.purgeOtherCheckpoints(scope)
        val prior=dao.checkpoint(scope,key)
        if(!refresh && prior==null) return@withTransaction
        val projected=MobsterSearchSnapshot.encode(MobsterSearchSnapshot.decode(payload),
            MobsterFeedRestore::publicPage,MobsterFeedRestore::publicArtwork) ?: return@withTransaction
        val rows=MobsterSearchSnapshot.decode(projected).distinctBy { it.id }.mapIndexed { i,r ->
            CachedIndexedVideo(scope,key,r.id,i,r.title,r.url,r.domain,r.thumbnail,r.creator,r.duration,r.publishedAtMillis)
        }
        dao.clearRows(scope,key); dao.insert(rows)
        dao.checkpoint(CachedSearchCheckpoint(scope,key,if(refresh)now()else prior!!.writtenAt))
        for(extra in dao.excess(scope)) { dao.clearRows(scope,extra); dao.clearCheckpoint(scope,extra) }
        requireCurrent()
    } }

    suspend fun clear()=MobsterSearchDiskCache.writes.withLock { db.withTransaction {
        requireCurrent(); dao.clearRows(scope,key); dao.clearCheckpoint(scope,key); requireCurrent()
    } }
    companion object { const val RETAIN_MS=60L*60*1000 }
}
