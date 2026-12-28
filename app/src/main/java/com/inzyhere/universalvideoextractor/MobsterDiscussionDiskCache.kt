package com.inzyhere.universalvideoextractor

import android.content.Context
import androidx.room.withTransaction
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject

/** Last authorized public/approved discussion presentation only. Media/GIF
 * refs, pending text, cursor and grants never persist. Fresh access required. */
internal object MobsterDiscussionDiskCache {
    val writes=Mutex()
    private val io=CoroutineScope(SupervisorJob()+Dispatchers.IO)
    @Volatile private var app:Context?=null
    fun initialize(context:Context) { app=context.applicationContext }
    fun scope(owner:String)=MobsterLibraryPagingCache.key("discussion-v1:"+owner)
    fun purge(owner:String?) {
        val context=app ?: return
        io.launch { writes.withLock {
            if(MobsterSession.accountId.value!=owner || !MobsterMetadataDatabase.exists(context)) return@withLock
            runCatching {
                val db=MobsterDiscussionCacheDatabase.get(context)
                db.metadataRoom.withTransaction {
                    if(MobsterSession.accountId.value!=owner) throw CancellationException("Discussion owner changed")
                    val dao=db.discussion()
                    if(owner==null) { dao.clearAllRows(); dao.clearAllPages() }
                    else { dao.purgeOtherRows(scope(owner)); dao.purgeOtherPages(scope(owner)) }
                    if(MobsterSession.accountId.value!=owner) throw CancellationException("Discussion owner changed")
                }
            }
        } }
    }
    fun project(rows:List<JSONObject>):List<JSONObject> {
        val approved=rows.asSequence().filter { it.optString("state")=="approved" }.take(80)
            .map { JSONObject(it.toString()).apply { remove("attachment"); remove("gif"); remove("pendingReplyCount") } }
            .toList()
        val payload=MobsterDiscussionSnapshot.encode(approved,null) ?: return emptyList()
        return MobsterDiscussionSnapshot.decode(payload)?.rows.orEmpty().distinctBy { it.getString("commentId") }
    }
}

internal class MobsterDiscussionRepository(context:Context,private val owner:String,private val generation:Long,
    private val post:String,private val db: DiscussionMetadataStore = MobsterDiscussionCacheDatabase.get(context),
    private val now:()->Long=System::currentTimeMillis,
    private val active:()->Boolean={ MobsterSession.accountId.value==owner && MobsterSession.sessionGeneration.value==generation }) {
    private val key=MobsterDiscussionDiskCache.scope(owner)
    private val postKey=MobsterLibraryPagingCache.key(post)
    private val dao=db.discussion()
    private fun threadKey(parent:String?)=parent?.let(MobsterLibraryPagingCache::key) ?: "root"
    private fun requireCurrent(){ if(!active()) throw CancellationException("Discussion changed") }

    suspend fun read(parent:String?):List<JSONObject>? = MobsterDiscussionDiskCache.writes.withLock { db.metadataRoom.withTransaction {
        requireCurrent()
        dao.purgeOtherRows(key); dao.purgeOtherPages(key)
        val thread=threadKey(parent)
        val checkpoint=dao.checkpoint(key,postKey,thread) ?: return@withTransaction null
        if(now()-checkpoint.writtenAt !in 0 until RETAIN_MS) {
            dao.clearRows(key,postKey,thread); dao.clearCheckpoint(key,postKey,thread); return@withTransaction null
        }
        val rows=MobsterDiscussionDiskCache.project(dao.rows(key,postKey,thread).map { JSONObject(it.payload) })
        requireCurrent()
        rows
    } }

    suspend fun save(parent:String?,items:List<JSONObject>,refresh:Boolean,guard:()->Boolean={true})=
        MobsterDiscussionDiskCache.writes.withLock { db.metadataRoom.withTransaction {
            requireCurrent()
            if(!guard()) return@withTransaction
            dao.purgeOtherRows(key); dao.purgeOtherPages(key)
            val thread=threadKey(parent)
            val prior=dao.checkpoint(key,postKey,thread)
            if(!refresh && prior==null) return@withTransaction
            val rows=MobsterDiscussionDiskCache.project(items).mapIndexed { i,row ->
                CachedDiscussionComment(key,postKey,thread,row.getString("commentId"),i,row.toString())
            }
            dao.clearRows(key,postKey,thread); dao.insert(rows)
            dao.checkpoint(DiscussionCheckpoint(key,postKey,thread,if(refresh)now() else prior!!.writtenAt))
            for(extra in dao.excess(key)) {
                dao.clearRows(key,extra.post,extra.thread); dao.clearCheckpoint(key,extra.post,extra.thread)
            }
            requireCurrent()
            if(!guard()) throw CancellationException("Discussion data changed")
        } }

    suspend fun clearPost()=MobsterDiscussionDiskCache.writes.withLock { db.metadataRoom.withTransaction {
        requireCurrent(); dao.clearPostRows(key,postKey); dao.clearPostPages(key,postKey); requireCurrent()
    } }
    companion object { const val RETAIN_MS=10L*60*1000 }
}
