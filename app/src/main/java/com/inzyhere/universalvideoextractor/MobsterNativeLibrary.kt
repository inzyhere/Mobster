package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import android.widget.Toast
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject

internal object MobsterNativeLibrary {
    data class Page(val entries: List<WatchHistoryEntry>, val nextCursor: String?)
    private val kinds = setOf("saved", "liked", "disliked", "history")
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val writes = Mutex()
    private val revision = MutableStateFlow(0L)
    val changes = revision.asStateFlow()
    private val publicReactionRevision = MutableStateFlow(0L)
    val reactionChanges = publicReactionRevision.asStateFlow()
    private val videoReactions = kotlinx.coroutines.flow.MutableSharedFlow<Pair<String, JSONObject>>(extraBufferCapacity = 8)
    val postReactions: kotlinx.coroutines.flow.SharedFlow<Pair<String, JSONObject>> = videoReactions
    data class ReactionState(val saved: Boolean, val liked: Boolean, val disliked: Boolean) {
        fun selected(kind: String): Boolean = when (kind) {
            "saved" -> saved
            "liked" -> liked
            "disliked" -> disliked
            else -> error("Unsupported reaction")
        }
    }
    private data class LibraryWrite(
        val context: Context, val owner: String, val kind: String,
        val body: JSONObject, val generation: Long, val toggle: Boolean = false
    )
    private val queue = Channel<LibraryWrite>(32)

    init {
        scope.launch {
            for (write in queue) {
                if (MobsterSession.accountId.value != write.owner || MobsterSession.sessionGeneration.value != write.generation) continue
                try {
                    writes.withLock {
                        val active = { MobsterSession.accountId.value == write.owner && MobsterSession.sessionGeneration.value == write.generation }
                        if (!active()) return@withLock
                        if (!write.toggle && MobsterLibraryOutbox.persist(write.owner, write.generation, write.kind, write.body))
                            return@withLock
                        check(MobsterLibraryOutbox.drain(write.owner, write.generation)) { "Pending library sync" }
                        if (!active()) return@withLock
                        if (write.toggle) {
                            val current = reactionState(write.owner, write.body.getString("url"))
                            val body = if (current.selected(write.kind))
                                JSONObject().put("action", "remove").put("url", write.body.getString("url"))
                            else write.body
                            performChange(write.owner, write.kind, body, write.body, requestGuard = active)
                        } else performChange(write.owner, write.kind, write.body, requestGuard = active)
                    }
                } catch (cancelled: CancellationException) {
                    if (MobsterSession.accountId.value == write.owner && MobsterSession.sessionGeneration.value == write.generation) throw cancelled
                } catch (_: Exception) {
                    if (MobsterSession.accountId.value == write.owner && MobsterSession.sessionGeneration.value == write.generation)
                        Toast.makeText(write.context, "Library change could not sync. Try again.", Toast.LENGTH_SHORT).show()
                }
            }
        }
    }

    suspend fun page(owner: String, kind: String, cursor: String? = null, requestGuard: (() -> Boolean)? = null): Page {
        require(kind in kinds)
        val query = "?limit=50" + (cursor?.let { "&cursor=" + Uri.encode(it) } ?: "")
        val generation = MobsterSession.sessionGeneration.value
        val response = MobsterSession.authenticated("GET", "/me/library/" + kind + query, expectedId = owner, requestGuard = requestGuard)
        if (requestGuard?.invoke() != false) MobsterLibraryOutbox.observeCapability(owner, generation, response.optBoolean("mutationReceiptsEnabled"), response.optBoolean("socialMutationReceiptsEnabled"))
        val rows = response.getJSONArray("items")
        val entries = List(rows.length()) { i -> entry(rows.getJSONObject(i)) }
        return Page(entries, if (response.isNull("nextCursor")) null else response.getString("nextCursor"))
    }

    /** Resolve only this private library entry, never retain a delivery URL in the local database. */
    suspend fun lookup(owner: String, kind: String, key: String, requestGuard: (() -> Boolean)? = null): WatchHistoryEntry? {
        require(kind in kinds && key.matches(Regex("[0-9a-f]{64}")))
        val result = MobsterSession.authenticated("GET", "/me/library/$kind?entryKey=$key", expectedId = owner, requestGuard = requestGuard)
        return result.optJSONObject("item")?.let(::entry)
    }

    private fun entry(item: JSONObject) = WatchHistoryEntry(url = item.getString("url"), title = item.getString("title"),
        thumbnail = item.optString("thumbnail"), uploader = item.optString("uploader"),
        platform = item.optString("platform", "Video"), watchedAt = item.getLong("watchedAt"))

    suspend fun change(owner: String, kind: String, body: JSONObject) {
        require(kind in kinds)
        val generation = MobsterSession.sessionGeneration.value
        writes.withLock {
            check(MobsterLibraryOutbox.drain(owner, generation)) { "Pending library sync" }
            performChange(owner, kind, body, requestGuard = { MobsterSession.sessionGeneration.value == generation && MobsterSession.accountId.value == owner })
        }
    }

    sealed interface PostReactionSubmission {
        data class Confirmed(val result:JSONObject):PostReactionSubmission
        data object Queued:PostReactionSubmission
    }

    internal class ReactionReceipt(private val mutationId:String) {
        private var receipt:JSONObject?=null
        private var failure:Exception?=null
        fun accept(id:String,result:JSONObject) { if(id==mutationId) receipt=result }
        fun reject(id:String,error:Exception) { if(id==mutationId) failure=error }
        fun result():PostReactionSubmission {
            failure?.let { throw it }
            return receipt?.let { PostReactionSubmission.Confirmed(it) } ?: PostReactionSubmission.Queued
        }
    }

    suspend fun reactToPost(owner: String, post: NativePost, action: String, wasDisliked: Boolean): PostReactionSubmission {
        require(action in setOf("like","dislike","none"))
        val kind = if (action == "dislike" || (action == "none" && wasDisliked)) "disliked" else "liked"
        val info = JSONObject().put("url", post.reference).put("title", post.title.take(300))
            .put("uploader", post.creator.take(200)).put("platform", "Mobster").put("action", "put")
        val body = if (action == "none") JSONObject().put("url", post.reference).put("action", "remove") else info
        val generation = MobsterSession.sessionGeneration.value
        return writes.withLock {
            val active={ MobsterSession.sessionGeneration.value==generation && MobsterSession.accountId.value==owner }
            if(!active()) throw CancellationException("Library session changed")
            val mutationId=MobsterLibraryOutbox.persistWithId(owner,generation,kind,body)
            if(mutationId==null) {
                check(MobsterLibraryOutbox.drain(owner,generation)) { "Pending library sync" }
                return@withLock PostReactionSubmission.Confirmed(
                    performChange(owner,kind,body,info,requestGuard=active))
            }
            if(MobsterLibraryOutbox.networkKnownUnavailable()) return@withLock PostReactionSubmission.Queued
            val receipt=ReactionReceipt(mutationId)
            MobsterLibraryOutbox.drain(owner,generation,onReceipt=receipt::accept,onRejected=receipt::reject)
            if(!active()) throw CancellationException("Library session changed")
            receipt.result()
        }
    }

    internal suspend fun drainOutbox(owner: String, generation: Long) = writes.withLock { MobsterLibraryOutbox.drain(owner, generation) }

    internal suspend fun replay(owner: String, kind: String, body: JSONObject, id: String, guard: () -> Boolean): JSONObject =
        performChange(owner, kind, body, idempotencyKey = id, requestGuard = guard)

    private suspend fun performChange(owner: String, kind: String, body: JSONObject, metadata: JSONObject = body,
                                      idempotencyKey: String? = null, requestGuard: (() -> Boolean)? = null): JSONObject {
        val url = body.optString("url")
        val request = if (kind in setOf("liked", "disliked")) {
            val reaction = JSONObject(body.toString())
            if (MobsterCommunityMedia.isReference(url)) reaction.put("postId", url.substringAfterLast('/'))
            else reaction.put("publicReaction", true)
        } else body
        val result = MobsterSession.authenticated("POST", "/me/library/" + kind, request, expectedId = owner, idempotencyKey = idempotencyKey, requestGuard = requestGuard)
        if (MobsterSession.accountId.value == owner && requestGuard?.invoke() != false) {
            MobsterNativeEngagement.confirmedLibraryChange(owner, kind, body, metadata)
            if (result.has("postId")) videoReactions.emit(owner to result)
            revision.value++
            if (kind in setOf("liked", "disliked")) publicReactionRevision.value++
        }
        return result
    }

    /** Native music uses the same public feedback row as the Music feed,
     * without creating a duplicate entry in the video library. */
    suspend fun setMusicPostReaction(owner: String, postId: String, reaction: String): JSONObject =
        writes.withLock {
            require(reaction in setOf("like", "dislike", "none"))
            val result = MobsterSession.authenticated("POST", "/community/likes",
                JSONObject().put("postId", postId).put("reaction", reaction), expectedId = owner)
            check(result.getString("postId") == postId && MobsterSession.accountId.value == owner)
            videoReactions.emit(owner to result)
            publicReactionRevision.value++
            result
        }

    suspend fun reactionState(owner: String, url: String): ReactionState {
        val body = JSONObject().put("url", url)
        if (!MobsterCommunityMedia.isReference(url)) body.put("publicReaction", true)
        val result = MobsterSession.authenticated("POST", "/me/library/state", body, expectedId = owner)
        return ReactionState(result.getBoolean("saved"), result.getBoolean("liked"),
            result.getBoolean("disliked"))
    }

    // Explicit set is used for double-tap like and direct remove actions.
    // A toggle is resolved against the server, not an uninitialized UI flag.
    fun requestReaction(context: Context, owner: String, kind: String,
                        entry: WatchHistoryEntry, selected: Boolean? = null) {
        require(kind in setOf("saved", "liked", "disliked"))
        val body = if (selected == false) JSONObject().put("action", "remove").put("url", entry.url)
        else JSONObject().put("action", "put").put("url", entry.url)
            .put("title", entry.title.take(300)).put("thumbnail", entry.thumbnail.take(2048)
                .takeIf { it.startsWith("https://") || it.startsWith("http://") }.orEmpty())
            .put("uploader", entry.uploader.take(200)).put("platform", entry.platform.take(80))
        enqueue(context, owner, kind, body, selected == null)
    }

    fun recordHistory(context: Context, owner: String, entry: WatchHistoryEntry) {
        changeHistory(context, owner, JSONObject().put("action", "put").put("url", entry.url)
            .put("title", entry.title.take(300)).put("thumbnail", entry.thumbnail.take(2048)
                .takeIf { it.startsWith("https://") || it.startsWith("http://") }.orEmpty())
            .put("uploader", entry.uploader.take(200)).put("platform", entry.platform.take(80)))
    }

    fun changeHistory(context: Context, owner: String, body: JSONObject) {
        enqueue(context, owner, "history", body)
    }

    private fun enqueue(context: Context, owner: String, kind: String, body: JSONObject,
                        toggle: Boolean = false) {
        if (MobsterSession.accountId.value != owner) return
        val app = context.applicationContext
        if (queue.trySend(LibraryWrite(app, owner, kind, body, MobsterSession.sessionGeneration.value, toggle)).isFailure) {
            scope.launch { Toast.makeText(app, "Library sync is busy.", Toast.LENGTH_SHORT).show() }
        }
    }
}
