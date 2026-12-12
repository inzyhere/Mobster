package com.inzyhere.universalvideoextractor

import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

/** External discovery only: never hand these records to a native stream resolver. */
internal object MobsterProviderFeedApi {
    enum class Source(val provider: String, val surface: String) {
        OPEN_MUSIC("openverse", "music"), HOME_VIDEO("peertube", "home"), LIVE_VIDEO("peertube", "live")
    }

    data class Continuation(
        val source: Source, val owner: String?, val query: String,
        val cursor: String, val session: String?, val legacy: Boolean = false,
        val batch: Boolean = false
    ) {
        init {
            require(query.length in 2..100)
            require(!legacy || !batch)
            if (legacy) {
                require(source == Source.OPEN_MUSIC && session == null && cursor.length in 1..1024)
            } else {
                require(session != null && UUID.fromString(session).toString() == session)
                require(cursor.length in 1..6600)
            }
            require(cursor.all { it in 'A'..'Z' || it in 'a'..'z' || it in '0'..'9' || it == '-' || it == '_' })
        }
    }

    data class Page(val rows: JSONArray, val next: Continuation?, val legacy: Boolean)

    data class Lane(val source: Source, val query: String, val continuation: Continuation? = null) {
        init {
            require(query == query.trim() && query.length in 2..100 && query.none { it.code < 32 })
        }
    }

    data class LaneResult(val lane: Lane, val status: String, val rows: JSONArray,
                          val next: Continuation?, val retryAfterSeconds: Int?) {
        val retryable: Boolean get() = status in setOf("busy","rate_limited","unavailable","deadline")
    }

    private suspend fun request(owner: String?, path: String, method: String = "GET",
                                body: JSONObject? = null, feedSession: String? = null): JSONObject {
        check(MobsterSession.accountId.value == owner) { "Account changed" }
        val result = if (owner == null) MobsterSession.call(method, path, body,feedSession=feedSession)
            else MobsterSession.authenticated(method, path, body, expectedId = owner,feedSession=feedSession)
        check(MobsterSession.accountId.value == owner) { "Account changed" }
        return result
    }

    internal fun fallbackAllowed(error: AccountError): Boolean =
        (error.status == 404 && error.code == "not_found") ||
            (error.status == 503 && error.code == "provider_batch_disabled")

    /** Batch transport preserves one independent result per requested lane.
     * It never retries a provider implicitly or downgrades a failed lane. */
    data class BatchPage(val lanes: List<LaneResult>, val orderedRows: List<Pair<Source, JSONObject>>,
                         val nativeMusic: JSONObject? = null, val jointOrder: JSONArray? = null)

    suspend fun batch(owner: String?, lanes: List<Lane>): List<LaneResult> =
        combined(owner,lanes).lanes

    suspend fun combined(owner: String?, lanes: List<Lane>, nativeQuery: String? = null,
                         feedSession: String? = null, primary: Boolean = false): BatchPage {
        val body = batchBody(owner, lanes)
        require(!primary || nativeQuery == null)
        if (primary) body.put("primary",true)
        nativeQuery?.let { body.put("nativeMusic",JSONObject().put("q",it)) }
        val response = request(owner, "/feed/providers/batch", "POST", body,feedSession)
        val parsed = parseBatch(owner, lanes, response)
        return BatchPage(parsed, orderedRows(parsed,response.getJSONArray("items")),
            response.optJSONObject("nativeMusic"),response.optJSONArray("jointOrder"))
    }

    /** Resolve ranking order only through rows already validated by lane scope.
     * The merged array cannot introduce a new source, URL or playback grant. */
    internal fun orderedRows(lanes: List<LaneResult>, order: JSONArray): List<Pair<Source,JSONObject>> {
        val byKey = lanes.associateBy { it.lane.source.provider + ":" + it.lane.source.surface }
        val originals = HashMap<Pair<String,String>,JSONObject>()
        for ((key,lane) in byKey) {
            for (i in 0 until lane.rows.length()) {
                val row = lane.rows.getJSONObject(i)
                val id = row.getString("id")
                require(id.startsWith(lane.lane.source.provider + ":"))
                require(originals.put(key to id,row) == null)
            }
        }
        require(order.length() <= originals.size)
        val seen = HashSet<String>()
        val output = ArrayList<Pair<Source,JSONObject>>()
        for (i in 0 until order.length()) {
            val entry = order.getJSONObject(i)
            val key = entry.getString("laneKey")
            val id = entry.getString("id")
            val lane = byKey[key] ?: error("Unexpected merged provider lane")
            val original = originals[key to id] ?: error("Unexpected merged provider row")
            require(original.getString("sourcePage") == entry.getString("sourcePage"))
            require(seen.add(id))
            output.add(lane.lane.source to original)
        }
        return output
    }

    internal fun batchBody(owner: String?, lanes: List<Lane>): JSONObject {
        require(lanes.size in 1..3 && lanes.map { it.source }.distinct().size == lanes.size)
        return JSONObject().put("lanes", JSONArray().apply {
            lanes.forEach { lane ->
                val row = JSONObject().put("provider",lane.source.provider)
                    .put("surface",lane.source.surface).put("q",lane.query)
                lane.continuation?.let { cursor ->
                    require(cursor.source == lane.source && cursor.owner == owner &&
                        cursor.query == lane.query && cursor.batch && !cursor.legacy)
                    row.put("cursor",cursor.cursor).put("session",cursor.session)
                }
                put(row)
            }
        })
    }

    internal fun parseBatch(owner: String?, lanes: List<Lane>, result: JSONObject): List<LaneResult> {
        require(result.opt("version") == 1)
        val rows = result.getJSONArray("lanes")
        require(rows.length() == lanes.size)
        val requested = lanes.associateBy { it.source.provider + ":" + it.source.surface }
        val parsed = LinkedHashMap<String,LaneResult>()
        for (i in 0 until rows.length()) {
            val row = rows.getJSONObject(i)
            val key = row.getString("key")
            val lane = requested[key] ?: error("Unexpected provider lane")
            require(key !in parsed)
            require(row.optString("provider") == lane.source.provider &&
                row.optString("surface") == lane.source.surface && row.optString("q") == lane.query)
            val status = row.getString("status")
            require(status in setOf("ok","busy","rate_limited","unavailable","deadline","invalid_cursor"))
            val items = row.getJSONArray("items")
            require(items.length() <= 20 && (status == "ok" || items.length() == 0))
            require(row.opt("hasMore") is Boolean)
            val more = row.getBoolean("hasMore")
            val following = row.optJSONObject("continuation")
            require(more == (following != null))
            val retry = status in setOf("busy","rate_limited","unavailable","deadline")
            require(!retry || more)
            require(status != "invalid_cursor" || !more)
            if (following != null) {
                require(following.optString("provider") == lane.source.provider &&
                    following.optString("surface") == lane.source.surface && following.optString("q") == lane.query)
            }
            val next = if (retry) {
                // A failed lane may not advance or replace the requested boundary.
                val old = lane.continuation
                require(following != null)
                require(if (old == null) following.isNull("cursor") && following.isNull("session")
                    else following.optString("cursor") == old.cursor && following.optString("session") == old.session)
                old
            } else following?.let {
                val cursor = it.getString("cursor")
                val session = it.getString("session")
                require(cursor != lane.continuation?.cursor &&
                    (lane.continuation == null || lane.continuation.session == session))
                Continuation(lane.source,owner,lane.query,cursor,session,batch=true)
            }
            val delay = if (retry) row.getInt("retryAfterSeconds").also { require(it in 1..86400) } else null
            // Existing per-provider parsers still validate media type, source URL,
            // identity and license. Never consume the untyped merged items array.
            parsed[key] = LaneResult(lane,status,items,next,delay)
        }
        return lanes.map { parsed.getValue(it.source.provider + ":" + it.source.surface) }
    }

    suspend fun page(source: Source, owner: String?, query: String,
                     continuation: Continuation? = null): Page {
        val term = query.trim()
        require(term.length in 2..100)
        if (continuation != null) {
            require(continuation.source == source && continuation.owner == owner && continuation.query == term)
        }
        if (continuation == null || continuation.batch) {
            val result = try { batch(owner,listOf(Lane(source,term,continuation))).single() }
            catch (e: AccountError) {
                // Rollout compatibility only, not a retry on quota/network/cursor failure.
                if (continuation != null || !fallbackAllowed(e)) throw e
                null
            }
            if (result != null) {
                if (result.status != "ok") {
                    val status = when (result.status) {
                        "rate_limited" -> 429
                        "invalid_cursor" -> 400
                        else -> 503
                    }
                    throw AccountError(status,"Provider discovery unavailable",
                        if (status == 400) "invalid_cursor" else "provider_lane_" + result.status)
                }
                return Page(result.rows,result.next,false)
            }
        }
        var legacy = continuation?.legacy == true
        val suffix = "?q=" + Uri.encode(term)
        val path = "/feed/providers/" + source.provider + suffix + "&surface=" + source.surface +
            if (continuation == null || legacy) "" else
                "&cursor=" + Uri.encode(continuation.cursor) + "&session=" + Uri.encode(continuation.session!!)
        val legacyPath = "/music/discover/openverse" + suffix +
            if (continuation == null || !legacy) "" else "&cursor=" + Uri.encode(continuation.cursor)
        val result = if (legacy) request(owner, legacyPath) else try {
            request(owner, path)
        } catch (e: AccountError) {
            // Only a missing route on an older backend can select the legacy
            // endpoint. Never bypass quota, authentication or cursor failures.
            if (source != Source.OPEN_MUSIC || continuation != null || e.status != 404) throw e
            legacy = true
            request(owner, legacyPath)
        }
        val session = if (legacy) {
            require(result.optString("provider") == "Openverse")
            null
        } else {
            require(result.optString("provider") == source.provider && result.optString("surface") == source.surface)
            result.getString("feedSessionId").also {
                require(UUID.fromString(it).toString() == it)
                require(continuation == null || continuation.session == it)
            }
        }
        val rows = result.getJSONArray("items")
        require(rows.length() <= 20)
        val cursor = result.optString("nextCursor").takeUnless { it.isBlank() || it == "null" }
        if (!legacy) {
            require(result.opt("hasMore") is Boolean && result.getBoolean("hasMore") == (cursor != null))
        }
        val next = cursor?.let {
            require(it != continuation?.cursor) { "Repeated provider continuation" }
            Continuation(source, owner, term, it, session, legacy)
        }
        return Page(rows, next, legacy)
    }
}
