package com.inzyhere.universalvideoextractor

import android.content.Context
import androidx.room.withTransaction
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

/** Public, server-ranked native presentation rows only. Never restore a feed
 * session token, cursor, live room, signed grant, or impression ownership. */
internal object MobsterNativeFeedDiskCache {
    val writes=Mutex()
    private val io=CoroutineScope(SupervisorJob()+Dispatchers.IO)
    @Volatile private var app:Context?=null
    fun initialize(context:Context) { app=context.applicationContext }
    fun scope(owner:String)=MobsterLibraryPagingCache.key("native-feed-v1:"+owner)
    fun purge(owner:String?) {
        val context=app ?: return
        io.launch { writes.withLock {
            if(MobsterSession.accountId.value!=owner || !MobsterMetadataDatabase.exists(context)) return@withLock
            runCatching {
                val db=MobsterNativeFeedCacheDatabase.get(context)
                db.metadataRoom.withTransaction {
                    if(MobsterSession.accountId.value!=owner) throw CancellationException("Feed account changed")
                    val dao=db.nativeFeed()
                    if(owner==null) { dao.clearAllRows(); dao.clearAllCheckpoints() }
                    else { dao.purgeOtherRows(scope(owner)); dao.purgeOtherCheckpoints(scope(owner)) }
                    if(MobsterSession.accountId.value!=owner) throw CancellationException("Feed account changed")
                }
            }
        } }
    }
    fun blocked(owner:String):Set<String> {
        val rejected=linkedSetOf<String>()
        MobsterNativeEngagement.snapshotRows(owner).forEach { row ->
            val url=row.optString("url")
            when(row.optString("type")) {
                "not_interested" -> if(url.isNotBlank()) rejected.add(url)
                "undo_not_interested" -> rejected.remove(url)
            }
        }
        return rejected
    }
    private fun id(value:String)=runCatching { UUID.fromString(value).toString()==value }.getOrDefault(false)
    /** Only callers consuming the authenticated ranked native feed may write
     * here. That endpoint checks public/approved/available eligibility in SQL. */
    fun project(post:NativePost,surface:String):JSONObject? {
        val row=post.row
        if(!post.public || post.kind !in setOf("text","video","image","audio") || !id(post.id) ||
            !id(post.creatorId) || row.optBoolean("notInterested") ||
            row.optString("sourceType") !in setOf("social_post","catalogue_asset") ||
            surface !in setOf("home","shorts","shorts-images")) return null
        if(surface=="shorts" && (post.kind!="video" || !row.optBoolean("isShort") || post.carousel)) return null
        if(surface=="shorts-images" && post.kind!="image") return null
        val out=JSONObject().put("sourceType",row.optString("sourceType"))
            .put("contentId",post.id).put("creatorId",post.creatorId).put("mediaType",post.kind)
            .put("publicationState","published").put("moderationState","approved").put("visibility","public")
        if(!post.asset) out.put("postId",post.id)
        for((field,max) in mapOf("creatorName" to 160,"displayName" to 160,"username" to 64,
            "title" to 300,"body" to 10000,"publishedAt" to 64,"createdAt" to 64,"language" to 32)) {
            val value=row.opt(field)
            if(value is String && value.length<=max) out.put(field,value)
        }
        for(field in listOf("avatarAssetId","creatorAvatarAssetId","attachmentContentId")) {
            val value=row.optString(field)
            if(id(value)) out.put(field,value)
        }
        for(field in listOf("durationMs","likeCount","commentCount","width","height")) {
            val v=row.optLong(field,-1); if(v>=0) out.put(field,v)
        }
        for(field in listOf("isShort","hasThumbnail","liked","disliked","following"))
            if(row.opt(field) is Boolean) out.put(field,row.getBoolean(field))
        if(!post.asset && row.has("attachmentContentIds")) {
            out.put("attachmentContentIds",JSONArray(post.pages.map { it.key }))
            out.put("attachmentMediaTypes",JSONArray(post.pages.map { it.kind }))
        }
        return out.takeIf { runCatching { NativePost(it) }.isSuccess }
    }
}

internal class MobsterNativeFeedRepository(context:Context,private val owner:String,private val generation:Long,
    private val surface:String,private val db: NativeFeedMetadataStore = MobsterNativeFeedCacheDatabase.get(context),
    private val now:()->Long=System::currentTimeMillis,
    private val active:()->Boolean={ MobsterSession.accountId.value==owner && MobsterSession.sessionGeneration.value==generation }) {
    private val key=MobsterNativeFeedDiskCache.scope(owner)
    private val dao=db.nativeFeed()
    init { require(surface in setOf("home","shorts","shorts-images")) }
    private fun requireCurrent() { if(!active()) throw CancellationException("Native feed account changed") }
    suspend fun read():List<NativePost> = MobsterNativeFeedDiskCache.writes.withLock { db.metadataRoom.withTransaction {
        requireCurrent()
        dao.purgeOtherRows(key); dao.purgeOtherCheckpoints(key)
        val checkpoint=dao.checkpoint(key,surface) ?: return@withTransaction emptyList()
        if(now()-checkpoint.writtenAt !in 0 until RETAIN_MS) {
            dao.clear(key,surface); dao.clearCheckpoint(key,surface)
            return@withTransaction emptyList()
        }
        val rows=dao.rows(key,surface).mapNotNull { value -> runCatching {
            NativePost(JSONObject(value.metadata))
        }.getOrNull()?.takeIf { MobsterNativeFeedDiskCache.project(it,surface)!=null } }
        requireCurrent()
        rows
    } }
    suspend fun save(incoming:List<NativePost>,append:Boolean,anchor:String?=null,guard:()->Boolean={true}) =
        MobsterNativeFeedDiskCache.writes.withLock { db.metadataRoom.withTransaction {
            requireCurrent()
            if(!guard()) return@withTransaction
            dao.purgeOtherRows(key); dao.purgeOtherCheckpoints(key)
            val prior=dao.checkpoint(key,surface)
            val validPrior=append && prior!=null && now()-prior.writtenAt in 0 until RETAIN_MS
            val existing=if(validPrior)dao.rows(key,surface) else emptyList()
            val fresh=incoming.mapNotNull { post -> MobsterNativeFeedDiskCache.project(post,surface)?.let {
                CachedNativeFeedPost(key,surface,post.id,0,it.toString())
            } }
            val incomingById=fresh.associateBy { it.identity }
            val unique=(existing.map { incomingById[it.identity] ?: it }+fresh).distinctBy { it.identity }
            val rows=MobsterFeedRestore.window(unique,anchor,MAX_ROWS) { it.identity }
                .mapIndexed { i,row -> row.copy(position=i) }
            dao.clear(key,surface); dao.insert(rows)
            dao.checkpoint(NativeFeedCheckpoint(key,surface,if(validPrior)prior!!.writtenAt else now()))
            requireCurrent()
            if(!guard()) throw CancellationException("Native feed invalidated")
        } }
    suspend fun clear()=MobsterNativeFeedDiskCache.writes.withLock { db.metadataRoom.withTransaction {
        requireCurrent(); dao.clear(key,surface); dao.clearCheckpoint(key,surface); requireCurrent()
    } }
    companion object { const val MAX_ROWS=128; const val RETAIN_MS=24L*3600*1000 }
}
