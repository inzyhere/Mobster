package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import androidx.paging.*
import androidx.room.withTransaction
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject
import java.util.UUID

internal object MobsterPublicProfileCache {
    val writes=Mutex()
    private val io=CoroutineScope(SupervisorJob()+Dispatchers.IO)
    @Volatile private var app:Context?=null
    fun initialize(context:Context) { app=context.applicationContext }
    fun scope(owner:String)=MobsterLibraryPagingCache.key("visitor-profile-v1:"+owner)
    fun purge(owner:String?) {
        val context=app ?: return
        io.launch { writes.withLock {
            if(MobsterSession.accountId.value!=owner || !MobsterMetadataDatabase.exists(context)) return@withLock
            runCatching {
                val db=MobsterPublicProfileDatabase.get(context)
                db.metadataRoom.withTransaction {
                    if(MobsterSession.accountId.value!=owner) throw CancellationException("Viewer changed")
                    val dao=db.visitorProfile()
                    if(owner==null) { dao.clearAllRows(); dao.clearAllPages(); dao.clearAllHeaders() }
                    else { dao.purgeOtherRows(scope(owner)); dao.purgeOtherPages(scope(owner)); dao.purgeOtherHeaders(scope(owner)) }
                    if(MobsterSession.accountId.value!=owner) throw CancellationException("Viewer changed")
                }
            }
        } }
    }
    fun projectHeader(target:String,row:JSONObject):JSONObject? {
        if(row.optString("accountId")!=target) return null
        val safe=MobsterProfileSnapshot.encode(row)?.let(::JSONObject) ?: return null
        return safe.put("accountId",target).put("following",row.optBoolean("following"))
    }
    fun projectMedia(target:String,tab:String,row:JSONObject,owner:String?=null):JSONObject? {
        val profileTab = MobsterProfileTab.entries.firstOrNull { it.cacheKey == tab }
        if (profileTab != null) {
            val asset = row.has("assetId")
            val safe = if (asset) {
                if (row.optString("creatorId") != target ||
                    row.optString("visibility") != "public" ||
                    row.optString("publicationState") != "published" ||
                    row.optString("moderationState") != "approved") return null
                projectMedia(target,"assets",row)
            } else {
                if (owner != target && (row.optString("visibility") != "public" ||
                    row.optString("publicationState") != "published" ||
                    row.optString("moderationState") != "approved" ||
                    row.optBoolean("notInterested"))) return null
                MobsterOwnProfileCache.project(target,row)
            }
            val post = safe?.let { runCatching { NativePost(it) }.getOrNull() } ?: return null
            return safe.takeIf { profileTab.accepts(post) }
        }
        if(tab=="posts") {
            if(row.optString("visibility")!="public" || row.optString("publicationState")!="published" ||
                row.optString("moderationState")!="approved" || row.optBoolean("notInterested")) return null
            return MobsterOwnProfileCache.project(target,row)
        }
        if(tab!="assets") return null
        // This route is target-bound by the authenticated server asset listing,
        // which only returns approved public catalogue assets.
        val candidate=JSONObject(row.toString()).put("creatorId",target).put("sourceType","catalogue_asset")
        val post=runCatching { NativePost(candidate) }.getOrNull() ?: return null
        if(post.kind !in setOf("image","video","audio") || !post.public) return null
        return MobsterNativeFeedDiskCache.project(post,"home")
    }
}

@OptIn(ExperimentalPagingApi::class)
internal class MobsterPublicProfileRepository(context:Context,private val owner:String,private val target:String,
    private val tab:String,private val generation:Long,
    private val db: VisitorProfileMetadataStore = MobsterPublicProfileDatabase.get(context),
    private val now:()->Long=System::currentTimeMillis,private val revision:()->Long={0L},
    private val active:()->Boolean={MobsterSession.accountId.value==owner && MobsterSession.sessionGeneration.value==generation},
    private val fetch:suspend(String?,()->Boolean)->JSONObject={cursor,guard->
        val route = MobsterProfileTab.entries.firstOrNull { it.cacheKey == tab }
        val path = if (route == null) "/"+tab+"?limit=20" else "/media?tab="+route.key+"&limit=20"
        MobsterSession.authenticated("GET","/community/profiles/"+Uri.encode(target)+path+
            (cursor?.let { "&cursor="+Uri.encode(it) } ?: ""),expectedId=owner,requestGuard=guard)
    }) {
    private val key=MobsterPublicProfileCache.scope(owner)
    private val dao=db.visitorProfile()
    init { require(UUID.fromString(target).toString()==target && tab in (setOf("posts","assets") + MobsterProfileTab.entries.map { it.cacheKey })) }
    private fun requireCurrent() { if(!active()) throw CancellationException("Viewer changed") }
    val posts=Pager(PagingConfig(pageSize=20,prefetchDistance=6,initialLoadSize=20,enablePlaceholders=false,maxSize=200),
        remoteMediator=Mediator()) { dao.pagingSource(key,target,tab) }.flow.map { page -> page.map { NativePost(JSONObject(it.metadata)) } }

    private suspend fun purgeTarget(id:String) {
        dao.clearHeader(key,id)
        for(route in listOf("posts","assets") + MobsterProfileTab.entries.map { it.cacheKey }) { dao.clearRows(key,id,route); dao.clearPage(key,id,route) }
    }
    suspend fun readHeader():JSONObject? = MobsterPublicProfileCache.writes.withLock { db.metadataRoom.withTransaction {
        requireCurrent()
        val header=dao.header(key,target) ?: return@withTransaction null
        if(now()-header.writtenAt !in 0 until RETAIN_MS) { dao.clearHeader(key,target); return@withTransaction null }
        requireCurrent()
        MobsterPublicProfileCache.projectHeader(target,JSONObject(header.metadata))
    } }
    suspend fun saveHeader(row:JSONObject)=MobsterPublicProfileCache.writes.withLock { db.metadataRoom.withTransaction {
        requireCurrent()
        val safe=MobsterPublicProfileCache.projectHeader(target,row) ?: return@withTransaction
        dao.purgeOtherHeaders(key)
        dao.saveHeader(CachedVisitorHeader(key,target,safe.toString(),now()))
        for(id in dao.excess(key)) purgeTarget(id)
        requireCurrent()
    } }
    // A verified block/access denial may clear target rows even if the view
    // is already hidden, but never another account's rows.
    suspend fun clearTarget()=MobsterPublicProfileCache.writes.withLock { db.metadataRoom.withTransaction {
        purgeTarget(target)
    } }
    internal inner class Mediator:RemoteMediator<Int,CachedVisitorMedia>() {
        override suspend fun initialize():InitializeAction=MobsterPublicProfileCache.writes.withLock { db.metadataRoom.withTransaction {
            requireCurrent()
            dao.purgeOtherRows(key); dao.purgeOtherPages(key)
            val prior=dao.checkpoint(key,target,tab)
            val age=prior?.let{now()-it.writtenAt}
            if(age!=null && age !in 0 until RETAIN_MS) { dao.clearRows(key,target,tab); dao.clearPage(key,target,tab) }
            requireCurrent()
            if(prior!=null && age!=null && age in 0 until FRESH_MS && prior.revision==revision()) InitializeAction.SKIP_INITIAL_REFRESH
            else InitializeAction.LAUNCH_INITIAL_REFRESH
        } }
        override suspend fun load(loadType:LoadType,state:PagingState<Int,CachedVisitorMedia>):MediatorResult {
            if(loadType==LoadType.PREPEND) return MediatorResult.Success(true)
            try {
                requireCurrent()
                val prior=if(loadType==LoadType.APPEND)dao.checkpoint(key,target,tab)else null
                val cursor=prior?.nextCursor
                if(loadType==LoadType.APPEND && cursor==null) return MediatorResult.Success(true)
                val observed=revision()
                val guard={active() && revision()==observed}
                val result=fetch(cursor,guard)
                val items=result.getJSONArray("items")
                val rows=List(items.length()) { items.getJSONObject(it) }.mapNotNull {
                    MobsterPublicProfileCache.projectMedia(target,tab,it,owner)
                }.map { NativePost(it) }.distinctBy { it.id }
                val next=MobsterOwnProfileCache.validCursor(result.optString("nextCursor")).takeIf { it!=cursor && items.length()>0 }
                var end=false
                MobsterPublicProfileCache.writes.withLock { db.metadataRoom.withTransaction {
                    if(!guard()) throw CancellationException("Profile changed")
                    if(loadType==LoadType.REFRESH) { dao.clearRows(key,target,tab); dao.clearPage(key,target,tab) }
                    val first=(dao.lastPosition(key,target,tab) ?: -1)+1
                    val available=(300-dao.count(key,target,tab)).coerceAtLeast(0)
                    dao.insert(rows.take(available).mapIndexed { i,post->CachedVisitorMedia(key,target,tab,post.id,first+i,post.row.toString()) })
                    end=next==null || dao.count(key,target,tab)>=300
                    dao.savePage(VisitorProfileCheckpoint(key,target,tab,if(end)null else next,prior?.writtenAt ?: now(),prior?.revision ?: observed))
                    for(id in dao.excessMedia(key)) purgeTarget(id)
                    if(!guard()) throw CancellationException("Profile changed")
                } }
                return MediatorResult.Success(end)
            } catch(c:CancellationException) { throw c }
            catch(e:Exception) {
                if(e is AccountError && e.status in setOf(400,401,403,404) && active()) clearTarget()
                return MediatorResult.Error(e)
            }
        }
    }
    companion object { const val FRESH_MS=30_000L; const val RETAIN_MS=60*60*1000L }
}
