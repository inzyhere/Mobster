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
        val cursor: String, val session: String?, val legacy: Boolean = false
    ) {
        init {
            require(query.length in 2..100)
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

    private suspend fun request(owner: String?, path: String): JSONObject {
        check(MobsterSession.accountId.value == owner) { "Account changed" }
        val result = if (owner == null) MobsterSession.call("GET", path)
            else MobsterSession.authenticated("GET", path, expectedId = owner)
        check(MobsterSession.accountId.value == owner) { "Account changed" }
        return result
    }

    suspend fun page(source: Source, owner: String?, query: String,
                     continuation: Continuation? = null): Page {
        val term = query.trim()
        require(term.length in 2..100)
        if (continuation != null) {
            require(continuation.source == source && continuation.owner == owner && continuation.query == term)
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
