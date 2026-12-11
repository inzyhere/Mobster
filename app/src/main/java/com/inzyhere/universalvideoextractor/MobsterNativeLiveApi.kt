package com.inzyhere.universalvideoextractor

import android.net.Uri
import android.os.SystemClock
import org.json.JSONObject
import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.ensureActive

/** Native room metadata is deliberately separate from playable video and external source records. */
internal object MobsterNativeLiveApi {
    const val PAGE_SIZE = 20
    const val MAX_PAGES = 20
    const val STATUS_TTL_MS = 60_000L

    internal fun opaque(value: String, min: Int, max: Int): Boolean =
        value.length in min..max && value.all {
            it in 'a'..'z' || it in 'A'..'Z' || it in '0'..'9' || it == '-' || it == '_'
        }

    data class Continuation(val owner: String?, val session: String, val cursor: String, val pages: Int) {
        init {
            require(opaque(session, 20, 256) && opaque(cursor, 1, 4096))
            require(pages in 1 until MAX_PAGES)
        }
        override fun toString() = "NativeLiveContinuation(pages=$pages)"
    }

    data class Room(val roomId: String, val contentId: String, val creatorId: String,
                    val title: String, val creator: String, val state: String,
                    val start: Instant, val end: Instant, val observedAt: Long,
                    val viewerAccess: Boolean = false) {
        fun status(now: Long, wallTime: Instant): String =
            when {
                !wallTime.isBefore(end) -> "Schedule ended"
                now < observedAt || now - observedAt > STATUS_TTL_MS -> "Status needs refresh"
                state == "live" -> "Live at last check"
                state == "upcoming" && wallTime.isBefore(start) -> "Upcoming"
                else -> "Status needs refresh"
            }
    }
    data class Page(val rooms: List<Room>, val next: Continuation?, val capped: Boolean)

    private fun uuid(value: String): String? =
        runCatching { UUID.fromString(value).toString() }.getOrNull()?.takeIf { it == value }

    internal fun parse(row: JSONObject, observedAt: Long): Room? {
        if (row.optString("sourceType") != "native_live_room" || row.optString("mediaType") != "video" ||
            row.optString("statusSource") != "trusted_room_state" || row.optString("playbackPolicy") != "unavailable" ||
            !row.has("mediaUrl") || !row.isNull("mediaUrl") ||
            !row.has("thumbnailUrl") || !row.isNull("thumbnailUrl")) return null
        val id = uuid(row.optString("roomId")) ?: return null
        if (row.optString("feedItemId") != id) return null
        val contentId = uuid(row.optString("contentId")) ?: return null
        val creatorId = uuid(row.optString("creatorId")) ?: return null
        val title = row.optString("title").trim().take(300)
        val state = row.optString("liveState")
        if (title.isBlank() || state !in setOf("live", "upcoming")) return null
        val start = runCatching { Instant.parse(row.optString("scheduledStart")) }.getOrNull() ?: return null
        val end = runCatching { Instant.parse(row.optString("scheduledEnd")) }.getOrNull() ?: return null
        if (!end.isAfter(start) || java.time.Duration.between(start, end).seconds > 86400) return null
        return Room(id, contentId, creatorId, title, row.optString("creatorName").trim().take(160),
            state, start, end, observedAt, state == "live" && row.opt("viewerAccess") == true)
    }

    suspend fun page(owner: String?, continuation: Continuation? = null): Page {
        require(continuation == null || continuation.owner == owner)
        check(MobsterSession.accountId.value == owner) { "Account changed" }
        val path = "/feed?surface=live&limit=$PAGE_SIZE" +
            (continuation?.let { "&cursor=" + Uri.encode(it.cursor) } ?: "")
        val response = if (owner == null)
            MobsterSession.call("GET", path, feedSession = continuation?.session)
        else MobsterSession.authenticated("GET", path, expectedId = owner, feedSession = continuation?.session)
        kotlinx.coroutines.currentCoroutineContext().ensureActive()
        check(MobsterSession.accountId.value == owner) { "Account changed" }
        require(response.optString("surface") == "live")
        val session = response.getString("feedSessionToken")
        require(opaque(session, 20, 256) && (continuation == null || session == continuation.session))
        val array = response.getJSONArray("items")
        require(array.length() <= PAGE_SIZE)
        val cursor = response.optString("nextCursor").takeUnless { it.isBlank() || it == "null" }
        require(response.opt("hasMore") is Boolean && response.getBoolean("hasMore") == (cursor != null))
        if (cursor != null) require(opaque(cursor, 1, 4096) && cursor != continuation?.cursor)
        val pages = (continuation?.pages ?: 0) + 1
        val observed = SystemClock.elapsedRealtime()
        val rooms = (0 until array.length()).mapNotNull { index ->
            array.optJSONObject(index)?.let { parse(it, observed) }
        }.distinctBy { it.roomId }
        val capped = cursor != null && pages >= MAX_PAGES
        return Page(rooms, if (cursor != null && !capped) Continuation(owner, session, cursor, pages) else null, capped)
    }
}
