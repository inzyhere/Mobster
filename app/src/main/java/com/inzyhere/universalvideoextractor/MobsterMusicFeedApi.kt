package com.inzyhere.universalvideoextractor

import android.net.Uri
import org.json.JSONObject
import org.json.JSONArray
import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

internal object MobsterMusicFeedApi {
    data class Feedback(val liked: Boolean = false, val saved: Boolean = false, val hidden: Boolean = false)
    data class Page(val tracks: List<PlayerQueueItem>, val cursor: String?, val feedback: Map<String, Feedback>)
    private data class FeedSession(val owner: String?, val token: String, val generation:Long)
    @Volatile private var current: FeedSession? = null
    private val pageMutex = Mutex()
    private val feedbackChanges=MutableStateFlow(0L)
    val feedbackRevision=feedbackChanges.asStateFlow()
    private fun session(owner:String?)=current?.takeIf {
        it.owner==owner && it.generation==MobsterSession.sessionGeneration.value && MobsterSession.accountId.value==owner
    }
    fun sessionMarker(owner:String?):String?=session(owner)?.let {
        MobsterLibraryPagingCache.key("music-session:"+it.generation+":"+it.token)
    }
    fun contentId(key: String): String? = key.takeIf { it.startsWith("mobster-audio:") }
        ?.removePrefix("mobster-audio:")?.let { runCatching { UUID.fromString(it).toString() }.getOrNull() }
    private suspend fun request(owner: String?, method: String, path: String, body: JSONObject? = null,
                                token: String? = null): JSONObject {
        val generation=MobsterSession.sessionGeneration.value
        val active={ MobsterSession.accountId.value==owner && MobsterSession.sessionGeneration.value==generation }
        check(active()) { "Account changed" }
        val result = if (owner == null) MobsterSession.call(method, path, body, feedSession = token)
            else MobsterSession.authenticated(method, path, body, expectedId = owner, feedSession = token,requestGuard=active)
        check(active()) { "Account changed" }
        return result
    }
    data class OpenTrack(val id: String, val title: String, val creator: String,
                         val source: String, val license: String, val sourcePage: String, val licenseUrl: String)
    data class OpenPage(val tracks: List<OpenTrack>, val cursor: MobsterProviderFeedApi.Continuation?)
    suspend fun openMusic(owner: String?, query: String,
                          cursor: MobsterProviderFeedApi.Continuation? = null): OpenPage {
        val result = MobsterProviderFeedApi.page(MobsterProviderFeedApi.Source.OPEN_MUSIC, owner, query, cursor)
        return OpenPage(parseOpenRows(result.rows,result.legacy),result.next)
    }
    internal fun parseOpenRows(rows: JSONArray, legacy: Boolean = false): List<OpenTrack> {
        fun safeUrl(raw: String): Boolean {
            val uri = Uri.parse(raw)
            return uri.scheme == "https" && !uri.host.isNullOrBlank() && uri.userInfo == null &&
                (uri.port == -1 || uri.port == 443)
        }
        return (0 until rows.length()).mapNotNull { i ->
            val row = rows.optJSONObject(i) ?: return@mapNotNull null
            val rawId = row.optString("id")
            if (!legacy && (!rawId.startsWith("openverse:") ||
                row.optString("provider") != "openverse" || row.optString("mediaType") != "audio" ||
                row.optString("playbackPolicy") != "source_page_only" ||
                row.opt("licenseVerified") != false)) return@mapNotNull null
            val id = runCatching { UUID.fromString(rawId.removePrefix("openverse:")).toString() }.getOrNull() ?: return@mapNotNull null
            val sourcePage = row.optString("sourcePage")
            val licenseUrl = row.optString("licenseUrl")
            if (!safeUrl(sourcePage) || !safeUrl(licenseUrl)) return@mapNotNull null
            OpenTrack("openverse:" + id, row.optString("title").take(300), row.optString("creator").take(200),
                row.optString("source").take(80), row.optString("license").uppercase(java.util.Locale.ROOT),
                sourcePage, licenseUrl)
        }
    }
    data class Creator(val id: String, val name: String)
    data class CreatorPage(val creators: List<Creator>, val cursor: String?)
    suspend fun creators(owner: String?, query: String, cursor: String? = null): CreatorPage {
        val path = "/music/creators?limit=30&q=" + Uri.encode(query.take(100)) +
            if (cursor == null) "" else "&cursor=" + Uri.encode(cursor)
        val result = request(owner, "GET", path)
        val items = result.optJSONArray("items") ?: JSONArray()
        return CreatorPage((0 until minOf(items.length(), 50)).mapNotNull { i ->
            val row = items.optJSONObject(i) ?: return@mapNotNull null
            val id = runCatching { UUID.fromString(row.getString("creatorId")).toString() }.getOrNull() ?: return@mapNotNull null
            Creator(id, row.optString("creatorName").take(160))
        }, result.optString("nextCursor").takeUnless { it.isBlank() || it == "null" })
    }
    data class Playlist(val id: String, val name: String)
    suspend fun playlists(owner: String): List<Playlist> {
        val items = request(owner, "GET", "/music/playlists").optJSONArray("items") ?: JSONArray()
        return (0 until minOf(items.length(), 100)).mapNotNull { i ->
            val row = items.optJSONObject(i) ?: return@mapNotNull null
            val id = runCatching { UUID.fromString(row.getString("playlistId")).toString() }.getOrNull() ?: return@mapNotNull null
            Playlist(id, row.optString("name"))
        }
    }
    suspend fun changePlaylist(owner: String, action: String, id: String, name: String? = null, track: String? = null) {
        val body = JSONObject().put("action", action).put("playlistId", UUID.fromString(id).toString())
        name?.let { body.put("name", it) }
        track?.let { body.put("contentId", contentId(it) ?: error("Invalid track")) }
        val token = session(owner)?.token
        request(owner, "POST", "/music/playlists", body, token)
    }
    suspend fun page(owner: String?, cursor: String?, collection: String = "feed",
                     preview: Boolean = false): Page = pageMutex.withLock {
        val generation=MobsterSession.sessionGeneration.value
        if (preview) require(cursor == null && collection == "feed")
        val playlistId = collection.takeIf { it.startsWith("playlist:") }?.removePrefix("playlist:")
            ?.let { UUID.fromString(it).toString() }
        val creatorId = collection.takeIf { it.startsWith("creator:") }?.removePrefix("creator:")
            ?.let { UUID.fromString(it).toString() }
        val searchQuery = collection.takeIf { it.startsWith("search:") }?.removePrefix("search:")
            ?.trim()?.also { require(it.length in 2..100) }
        require(playlistId != null || creatorId != null || searchQuery != null || collection in setOf("feed", "recent", "saved", "liked"))
        if (collection != "feed" && creatorId == null && searchQuery == null) require(owner != null) { "Sign in to your music library" }
        val existing = session(owner)?.token
        if (preview) require(existing != null) { "No existing music session" }
        val endpoint = if (playlistId != null) "/music/playlists/$playlistId/tracks?limit=30"
            else if (searchQuery != null) "/feed?surface=music&limit=30&q=" + Uri.encode(searchQuery)
            else if (creatorId != null) "/feed?surface=music&limit=30&creatorId=" + creatorId
            else if (collection == "feed") "/feed?surface=music&limit=30" else "/music/library/$collection?limit=30"
        val path = endpoint + if (cursor == null) "" else "&cursor=" + Uri.encode(cursor)
        val result = try { request(owner, "GET", path, token = existing) }
        catch (e: AccountError) {
            if (preview || e.status != 401 || e.code != "invalid_feed_session" || cursor != null ||
                existing == null || MobsterSession.accountId.value != owner) throw e
            request(owner, "GET", path)
        }
        val token = result.getString("feedSessionToken")
        require(token.length in 20..256)
        check(MobsterSession.accountId.value==owner && MobsterSession.sessionGeneration.value==generation)
        if (preview) check(token == existing) { "Preview session changed" }
        else current = FeedSession(owner, token,generation)
        val tracks = parseNativeTracks(result,owner)
        val states = try { feedback(owner, tracks.map { it.url }) }
        catch (e: kotlinx.coroutines.CancellationException) { throw e }
        catch (_: Exception) { emptyMap() }
        check(MobsterSession.accountId.value==owner && MobsterSession.sessionGeneration.value==generation) { "Account changed" }
        Page(tracks, result.optString("nextCursor").takeUnless { it.isBlank() || it == "null" }, states)
    }

    private fun parseNativeTracks(result: JSONObject, owner: String?): List<PlayerQueueItem> {
        val items = result.optJSONArray("items") ?: JSONArray()
        return (0 until minOf(items.length(), 50)).mapNotNull { i ->
            val row = items.optJSONObject(i) ?: return@mapNotNull null
            if (row.optString("mediaType") != "audio" || row.optString("sourceType") != "catalogue_asset") return@mapNotNull null
            val id = runCatching { UUID.fromString(row.getString("contentId")).toString() }.getOrNull() ?: return@mapNotNull null
            PlayerQueueItem(url = "mobster-audio:" + id, title = row.optString("title").take(300),
                artist = row.optString("creatorName").take(160), platform = "Mobster",
                channelId = row.optString("creatorId"),
                nativeDownloadAccount = owner?.takeIf { row.opt("downloadAllowed") == true },
                thumbnail = row.optString("thumbnailUrl").takeIf { it.startsWith("https://") }.orEmpty())
        }
    }

    data class JointPage(val providers: MobsterProviderFeedApi.BatchPage, val native: Page?)
    suspend fun jointFirstPage(owner: String?,query: String,lanes: List<MobsterProviderFeedApi.Lane>): JointPage =
        pageMutex.withLock {
            val generation=MobsterSession.sessionGeneration.value
            val previous = session(owner)?.token
            val batch = MobsterProviderFeedApi.combined(owner,lanes,query,previous)
            val raw = batch.nativeMusic?.takeIf { it.optString("status") == "ok" }
            val native = raw?.let {
                val token = it.getString("feedSessionToken")
                require(token.length in 20..256 && (previous == null || token == previous))
                val cursor = it.optString("nextCursor").takeUnless { value -> value.isBlank() || value == "null" }
                require(cursor == null || cursor.length <= 4096)
                check(MobsterSession.accountId.value == owner)
                check(MobsterSession.sessionGeneration.value==generation)
                current = FeedSession(owner,token,generation)
                Page(parseNativeTracks(it,owner),cursor,emptyMap())
            }
            JointPage(batch,native)
        }

    suspend fun feedback(owner: String?, keys: List<String>): Map<String, Feedback> {
        val ids = keys.mapNotNull(::contentId).distinct().take(100)
        if (ids.isEmpty()) return emptyMap()
        val token = session(owner)?.token ?: error("Music feed session unavailable")
        val result = request(owner, "GET", "/feed/feedback?contentIds=" + Uri.encode(ids.joinToString(",")), token = token)
        val rows = result.optJSONArray("items") ?: JSONArray()
        return buildMap {
            for (i in 0 until rows.length()) {
                val row = rows.optJSONObject(i) ?: continue
                val id = row.optString("contentId")
                if (id in ids) put("mobster-audio:" + id, Feedback(row.optBoolean("liked"), row.optBoolean("saved"), row.optBoolean("notInterested")))
            }
        }
    }
    suspend fun canDownload(key: String, owner: String): Boolean {
        val id = contentId(key) ?: return false
        val result = request(owner, "GET", "/music/tracks/" + id + "/download-eligibility")
        return result.optString("contentId") == id && result.opt("downloadAllowed") == true
    }
    suspend fun downloadGrant(key: String, owner: String): JSONObject {
        val id = contentId(key) ?: error("Invalid music identity")
        return request(owner, "GET", "/music/tracks/" + id + "/download")
    }
    suspend fun resolve(key: String, owner: String?): JSONObject {
        val generation = MobsterSession.sessionGeneration.value
        val id = contentId(key) ?: error("Invalid music identity")
        val token = session(owner)?.token ?: error("Open the Music feed again")
        val response = request(owner, "GET", "/feed/music/" + id + "/playback", token = token)
        require(MobsterSession.sessionGeneration.value == generation && response.optString("contentId") == id)
        val url = response.getString("mediaUrl")
        val uri = Uri.parse(url)
        require(uri.scheme == "https" && !uri.host.isNullOrBlank() && uri.userInfo == null)
        return JSONObject().put("ok", true).put("audio_url", url)
            .put("native_session_generation", generation)
            .put("expiresInSeconds", response.optInt("expiresInSeconds", 0))
    }
    suspend fun event(key: String, kind: String, watchedMs: Long = 0L, owner: String? = MobsterSession.accountId.value) {
        val id = contentId(key) ?: return
        val token = session(owner)?.token ?: error("Music feed session unavailable")
        val event = JSONObject().put("eventId", UUID.randomUUID().toString()).put("contentId", id)
            .put("eventType", kind).put("occurredAt", Instant.now().toString())
            .put("surface", "music").put("watchedDurationMs", watchedMs.coerceIn(0L, 86400000L))
        val result = request(owner, "POST", "/feed/events", JSONObject().put("events", JSONArray().put(event)), token)
        check(result.optInt("accepted") == 1) { "Music feedback not accepted" }
        if(kind in setOf("like","unlike","save","unsave","not_interested","undo_not_interested"))
            feedbackChanges.update { it+1 }
    }
    fun encodeQueue(tracks: List<PlayerQueueItem>): String = JSONArray().apply {
        tracks.filter { contentId(it.url) != null }.take(30).forEach {
            put(JSONObject().put("url", it.url).put("title", it.title).put("artist", it.artist).put("thumbnail", it.thumbnail).put("creatorId", it.channelId))
        }
    }.toString()
    fun parseQueue(raw: String): List<PlayerQueueItem> = runCatching {
        val items = JSONArray(raw.take(50000))
        (0 until minOf(items.length(), 30)).mapNotNull { i ->
            val row = items.optJSONObject(i) ?: return@mapNotNull null
            val key = row.optString("url")
            if (contentId(key) == null) null else PlayerQueueItem(url = key, title = row.optString("title").take(300),
                artist = row.optString("artist").take(160), platform = "Mobster",
                channelId = row.optString("creatorId").take(36),
                thumbnail = row.optString("thumbnail").takeIf { it.startsWith("https://") }.orEmpty())
        }
    }.getOrDefault(emptyList())
}
