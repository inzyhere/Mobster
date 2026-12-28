package com.inzyhere.universalvideoextractor

import android.content.Context
import androidx.room.withTransaction
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject
import java.util.UUID

/** Private inbox metadata may render stale, while opening any activity still
 * requires the live account-authorized detail endpoint. Never cache live activity. */
internal object MobsterNoticeDiskCache {
    private val io = CoroutineScope(SupervisorJob()+Dispatchers.IO)
    val writes = Mutex()
    @Volatile private var app: Context? = null
    fun initialize(context: Context) { app=context.applicationContext }
    fun scope(owner: String) = MobsterLibraryPagingCache.key("notice-inbox-v1:"+owner)
    fun purge(owner: String?) {
        val context=app ?: return
        io.launch { writes.withLock {
            if(MobsterSession.accountId.value!=owner || !MobsterMetadataDatabase.exists(context)) return@withLock
            runCatching {
                val db=MobsterNoticeCacheDatabase.get(context)
                db.metadataRoom.withTransaction {
                    if(MobsterSession.accountId.value!=owner) throw CancellationException("Account changed")
                    val dao=db.notices()
                    if(owner==null) { dao.clearAllRows(); dao.clearAllCheckpoints() }
                    else { dao.purgeOtherRows(scope(owner)); dao.purgeOtherCheckpoints(scope(owner)) }
                    if(MobsterSession.accountId.value!=owner) throw CancellationException("Account changed")
                }
            }
        } }
    }
    private fun id(raw: String)=raw.takeIf { runCatching { UUID.fromString(it).toString()==it }.getOrDefault(false) }
    fun project(scope: String, position: Int, row: JSONObject): CachedActivityNotice? {
        val kind=row.optString("kind")
        if(kind=="creator_live" || !row.isNull("roomId") || !row.isNull("room") || kind.isBlank()) return null
        val noticeId=id(row.optString("id")) ?: return null
        val actor=id(row.optString("actorId")) ?: return null
        fun text(field:String,max:Int)=row.optString(field).takeIf { !row.isNull(field) }?.take(max).orEmpty()
        // Only the boolean marker survives; fresh detail resolves actual route.
        val external=row.optBoolean("externalDiscussion")
        return CachedActivityNotice(scope,noticeId,position,text("actorName",160),text("actorUsername",64),
            actor,kind.take(64),text("createdAt",64),row.optBoolean("read"),id(row.optString("postId")),
            id(row.optString("commentId")),id(row.optString("avatarAssetId")),
            text("contentTitle",300).takeIf { it.isNotBlank() },text("commentPreview",500).takeIf { it.isNotBlank() },external)
    }
    fun row(value:CachedActivityNotice)=JSONObject().put("id",value.noticeId).put("actorId",value.actorId)
        .put("actorName",value.displayName).put("actorUsername",value.username).put("kind",value.kind)
        .put("read",value.read).put("createdAt",value.createdAt)
        .put("postId",value.postId ?: JSONObject.NULL).put("commentId",value.commentId ?: JSONObject.NULL)
        .put("avatarAssetId",value.avatarId ?: JSONObject.NULL).apply {
            value.contentTitle?.let { put("contentTitle",it) }
            value.commentPreview?.let { put("commentPreview",it) }
            put("externalDiscussion",value.externalDiscussion)
        }
}

internal class MobsterNoticeRepository(context:Context,private val owner:String,private val generation:Long,
    private val db: NoticeMetadataStore = MobsterNoticeCacheDatabase.get(context),
    private val now:()->Long=System::currentTimeMillis,
    private val active:()->Boolean={ MobsterSession.accountId.value==owner && MobsterSession.sessionGeneration.value==generation }) {
    private val key=MobsterNoticeDiskCache.scope(owner)
    private val dao=db.notices()
    private fun requireCurrent() { if(!active()) throw CancellationException("Notice session changed") }

    suspend fun read(): List<JSONObject>? = MobsterNoticeDiskCache.writes.withLock { db.metadataRoom.withTransaction {
        requireCurrent()
        dao.purgeOtherRows(key); dao.purgeOtherCheckpoints(key)
        val checkpoint=dao.checkpoint(key) ?: return@withTransaction null
        if(now()-checkpoint.writtenAt !in 0 until MAX_AGE) {
            dao.clear(key); dao.clearCheckpoint(key); return@withTransaction null
        }
        val result=dao.rows(key).map(MobsterNoticeDiskCache::row)
        requireCurrent()
        result
    } }

    suspend fun save(items:List<JSONObject>, refresh:Boolean, guard:()->Boolean={true}) =
        MobsterNoticeDiskCache.writes.withLock { db.metadataRoom.withTransaction {
            requireCurrent()
            if(!guard()) return@withTransaction
            dao.purgeOtherRows(key); dao.purgeOtherCheckpoints(key)
            val previous=dao.checkpoint(key)
            if(!refresh && previous==null) return@withTransaction
            val rows=items.take(100).mapIndexedNotNull { index,row -> MobsterNoticeDiskCache.project(key,index,row) }
                .distinctBy { it.noticeId }
            dao.clear(key); dao.insert(rows)
            dao.checkpoint(NoticeCheckpoint(key,if(refresh)now() else previous!!.writtenAt))
            requireCurrent()
            // A concurrent local mutation must not resurrect dismissed rows.
            if(!guard()) throw CancellationException("Notice data changed")
        } }

    suspend fun clear() = MobsterNoticeDiskCache.writes.withLock { db.metadataRoom.withTransaction {
        requireCurrent(); dao.clear(key); dao.clearCheckpoint(key); requireCurrent()
    } }
    companion object { const val MAX_AGE=24L*60*60*1000 }
}
