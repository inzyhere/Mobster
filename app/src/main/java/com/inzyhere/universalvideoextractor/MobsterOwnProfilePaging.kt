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
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.util.UUID

internal object MobsterOwnProfileCache {
    val writeLock = Mutex()
    private val io = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    @Volatile private var app: Context? = null
    fun initialize(context: Context) { app = context.applicationContext }
    fun scope(owner: String) = MobsterLibraryPagingCache.key("own-profile-v1:" + owner)
    fun purge(owner: String?) {
        val context = app ?: return
        io.launch { writeLock.withLock {
            if (MobsterSession.accountId.value != owner ||
                !MobsterMetadataDatabase.exists(context)) return@withLock
            runCatching {
                val db = MobsterOwnProfileDatabase.get(context)
                db.metadataRoom.withTransaction {
                    val dao = db.ownProfile()
                    if (MobsterSession.accountId.value != owner) throw CancellationException("Account changed")
                    if (owner == null) {
                        dao.clearAllPosts(); dao.clearAllPages(); dao.clearAllHeaders()
                    } else {
                        val key = scope(owner)
                        dao.purgeOtherPosts(key); dao.purgeOtherPages(key); dao.purgeOtherHeaders(key)
                    }
                    if (MobsterSession.accountId.value != owner) throw CancellationException("Account changed")
                }
            }
        } }
    }
    private fun id(s: String) = runCatching { UUID.fromString(s).toString() == s }.getOrDefault(false)
    /** Only the authenticated owner's rows may be written from GET /me/posts. */
    fun project(owner: String, row: JSONObject): JSONObject? {
        if (!id(owner) || row.optString("authorId") != owner || !id(row.optString("postId"))) return null
        val kind = row.optString("postType")
        if (kind !in setOf("text", "image", "video", "audio") ||
            row.optString("visibility") !in setOf("public","followers","private") ||
            row.optString("publicationState").isBlank() || row.optString("moderationState").isBlank()) return null
        val safe = JSONObject()
        val strings = mapOf("postId" to 36,"authorId" to 36,"username" to 64,"displayName" to 160,
            "body" to 10000,"createdAt" to 64,"visibility" to 20,"publicationState" to 48,
            "moderationState" to 48,"postType" to 12,"mediaType" to 12)
        for ((key,max) in strings) {
            val value = row.opt(key)
            if (value is String && value.length <= max) safe.put(key,value)
        }
        for (key in listOf("attachmentContentId","avatarAssetId","creatorAvatarAssetId")) {
            val value = row.optString(key)
            if (id(value)) safe.put(key,value)
        }
        for (key in listOf("liked","disliked","isShort","following")) if (row.opt(key) is Boolean)
            safe.put(key,row.getBoolean(key))
        for (key in listOf("likeCount","commentCount","durationMs","width","height")) if (row.optLong(key,-1) >= 0)
            safe.put(key,row.getLong(key))
        val attachments = row.optJSONArray("attachmentContentIds")
        val types = row.optJSONArray("attachmentMediaTypes")
        if (attachments != null && attachments.length() == 0 && kind != "text") return null
        if (attachments != null && attachments.length() > 0) {
            if (attachments.length() !in 1..10 ||
                (0 until attachments.length()).any { !id(attachments.optString(it)) }) return null
            safe.put("attachmentContentIds",JSONArray(List(attachments.length()) { attachments.getString(it) }))
            if (types != null) {
                if (types.length()!=attachments.length() ||
                    (0 until types.length()).any { types.optString(it) !in setOf("image","video","audio") }) return null
                safe.put("attachmentMediaTypes",JSONArray(List(types.length()) { types.getString(it) }))
            }
        }
        return safe.takeIf { runCatching { NativePost(it) }.isSuccess }
    }
    fun validCursor(value: String?): String? = value?.takeIf {
        it.length <= 160 && runCatching {
            val parts=it.split('|'); parts.size==2 && java.time.OffsetDateTime.parse(parts[0]).let { true } && id(parts[1])
        }.getOrDefault(false)
    }
}

@OptIn(ExperimentalPagingApi::class)
internal class MobsterOwnProfileRepository(
    context: Context, private val owner: String, private val generation: Long,
    private val db: OwnProfileMetadataStore =  MobsterOwnProfileDatabase.get(context),
    private val now: () -> Long = System::currentTimeMillis,
    private val contentRevision: () -> Long = {0L},
    private val publicationRevision: () -> Long = {0L},
    private val active: () -> Boolean = { MobsterSession.accountId.value == owner && MobsterSession.sessionGeneration.value == generation },
    private val fetch: suspend (String?, () -> Boolean) -> JSONObject = { cursor, guard ->
        MobsterSession.authenticated("GET","/me/posts?limit=20" + (cursor?.let { "&cursor="+Uri.encode(it) } ?: ""),
            expectedId=owner, requestGuard=guard) }
) {
    private val key = MobsterOwnProfileCache.scope(owner)
    private val dao = db.ownProfile()
    private fun requireCurrent() { if (!active()) throw CancellationException("Profile session changed") }
    val posts = Pager(PagingConfig(pageSize=20,prefetchDistance=6,initialLoadSize=20,enablePlaceholders=false,maxSize=200),
        remoteMediator=Mediator()) { dao.pagingSource(key) }.flow.map { data ->
        data.map { NativePost(JSONObject(it.metadata)) }
    }
    suspend fun readHeader(): JSONObject? {
        requireCurrent()
        val cached = dao.header(key) ?: return null
        if (now()-cached.writtenAt !in 0 until RETAIN_MS || !active()) return null
        return JSONObject().put("displayName",cached.displayName).put("username",cached.username)
            .put("bio",cached.bio).put("avatarAssetId",cached.avatar ?: JSONObject.NULL)
            .apply {
                cached.published?.let { put("publishedCount",it) }
                cached.followers?.let { put("followerCount",it) }
                cached.following?.let { put("followingCount",it) }
                MobsterProfileSnapshot.validator(cached.validator)?.let { put("_etag",it) }
            }
    }
    suspend fun saveHeader(profile: JSONObject) {
        val projected = MobsterProfileSnapshot.encode(profile)?.let(::JSONObject) ?: return
        fun count(field: String) = projected.optLong(field,-1).takeIf { it>=0 }
        MobsterOwnProfileCache.writeLock.withLock { db.metadataRoom.withTransaction {
            requireCurrent()
            dao.purgeOtherHeaders(key)
            dao.saveHeader(CachedOwnProfileHeader(key,projected.optString("displayName"),projected.optString("username"),
                projected.optString("bio"),projected.optString("avatarAssetId").takeIf { !projected.isNull("avatarAssetId") && it.isNotBlank() },
                count("publishedCount"),count("followerCount"),count("followingCount"),now(),
                MobsterProfileSnapshot.validator(projected.optString("_etag"))))
            requireCurrent()
        } }
    }
    suspend fun clearHeader() = MobsterOwnProfileCache.writeLock.withLock { db.metadataRoom.withTransaction {
        requireCurrent(); dao.clearHeader(key); requireCurrent()
    } }
    internal inner class Mediator : RemoteMediator<Int,CachedOwnPost>() {
        override suspend fun initialize(): InitializeAction = MobsterOwnProfileCache.writeLock.withLock { db.metadataRoom.withTransaction {
            requireCurrent()
            dao.purgeOtherPosts(key); dao.purgeOtherPages(key)
            val prev = dao.checkpoint(key)
            val age = prev?.let { now()-it.writtenAt }
            if (age != null && age !in 0 until RETAIN_MS) { dao.clearPosts(key); dao.clearCheckpoint(key) }
            requireCurrent()
            if (prev!=null && age!=null && age in 0 until FRESH_MS &&
                prev.contentRevision==contentRevision() && prev.publicationRevision==publicationRevision()) InitializeAction.SKIP_INITIAL_REFRESH
            else InitializeAction.LAUNCH_INITIAL_REFRESH
        } }
        override suspend fun load(loadType: LoadType, state: PagingState<Int,CachedOwnPost>): MediatorResult {
            if (loadType==LoadType.PREPEND) return MediatorResult.Success(true)
            try {
                requireCurrent()
                val prev = if (loadType==LoadType.APPEND) dao.checkpoint(key) else null
                val cursor = prev?.nextCursor
                if (loadType==LoadType.APPEND && cursor==null) return MediatorResult.Success(true)
                val remote=contentRevision(); val local=publicationRevision()
                val guard={ active() && contentRevision()==remote && publicationRevision()==local }
                val result=fetch(cursor,guard)
                val items=result.getJSONArray("items")
                val rows=List(items.length()) { items.getJSONObject(it) }
                    .mapNotNull { MobsterOwnProfileCache.project(owner,it) }.distinctBy { it.getString("postId") }
                val next=MobsterOwnProfileCache.validCursor(result.optString("nextCursor")).takeIf { it!=cursor && rows.isNotEmpty() }
                var end=false
                MobsterOwnProfileCache.writeLock.withLock { db.metadataRoom.withTransaction {
                    if (!guard()) throw CancellationException("Profile changed")
                    if (loadType==LoadType.REFRESH) { dao.clearPosts(key); dao.clearCheckpoint(key) }
                    val first=(dao.lastPosition(key) ?: -1)+1
                    val available=(500-dao.count(key)).coerceAtLeast(0)
                    dao.insertPosts(rows.take(available).mapIndexed { i,row -> CachedOwnPost(key,row.getString("postId"),first+i,row.toString()) })
                    end=next==null || dao.count(key)>=500
                    dao.saveCheckpoint(OwnProfileCheckpoint(key,if(end)null else next,prev?.writtenAt ?: now(),prev?.contentRevision ?: remote,prev?.publicationRevision ?: local))
                    if (!guard()) throw CancellationException("Profile changed")
                } }
                return MediatorResult.Success(end)
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) {
                if (failure is AccountError && failure.status in setOf(401,403,404) && active()) {
                    MobsterOwnProfileCache.writeLock.withLock { db.metadataRoom.withTransaction {
                        requireCurrent(); dao.clearPosts(key); dao.clearCheckpoint(key); requireCurrent()
                    } }
                }
                return MediatorResult.Error(failure)
            }
        }
    }
    companion object { const val FRESH_MS=60_000L; const val RETAIN_MS=24L*3600*1000 }
}
