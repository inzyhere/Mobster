package com.inzyhere.universalvideoextractor

import android.content.Context
import android.widget.Toast
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

/** Explicit transfer only. Never retries a rejected snapshot with a new revision. */
internal object MobsterEngagementSync {
    data class State(val enabled: Boolean, val revision: Long, val events: List<JSONObject>)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    private fun decode(result: JSONObject): State {
        val rows = result.getJSONArray("events")
        require(rows.length() <= 200)
        return State(result.getBoolean("enabled"), result.getLong("revision"),
            List(rows.length()) { rows.getJSONObject(it) })
    }

    suspend fun read(owner: String): State =
        decode(MobsterSession.authenticated("GET", "/me/engagement", expectedId = owner))

    suspend fun action(owner: String, name: String, revision: Long? = null,
                       events: JSONArray? = null): State {
        val body = JSONObject().put("action", name)
        revision?.let { body.put("expectedRevision", it) }
        events?.let { body.put("events", it) }
        return decode(MobsterSession.authenticated("POST", "/me/engagement", body, expectedId = owner))
    }

    fun snapshot(owner: String): JSONArray {
        val rows = MobsterNativeEngagement.snapshotRows(owner)
        val newest = ArrayList<JSONObject>()
        // Keep a margin for JSON encoding differences and request framing.
        var remaining = 30 * 1024
        for (event in rows.asReversed().take(200)) {
            val row = JSONObject(event.toString())
            row.remove("thumbnail")
            val url = row.optString("url")
            val parsed = runCatching { java.net.URI(url) }.getOrNull()
            val nativeAudio = MobsterMusicFeedApi.contentId(url)?.let { url=="mobster-audio:"+it } == true
            if (url.isNotEmpty() && !nativeAudio && (parsed == null ||
                parsed.scheme !in setOf("http", "https") || parsed.host.isNullOrBlank() ||
                parsed.userInfo != null || url.any { it.isWhitespace() })) continue
            if (url.isEmpty() && row.optString("type") != "search") continue
            val media = row.optString("media_type")
            if (media.isNotEmpty() && media !in setOf("image","text","audio","video","live")) continue
            if (nativeAudio && media.isNotEmpty() && media!="audio") continue
            val kind=row.optString("type")
            if(kind in setOf("image_view_duration","text_view_duration") &&
                (nativeAudio || media!=kind.substringBefore("_") || row.optLong("value") !in 1L..20L)) continue
            if (row.toString().contains("\\u0000")) continue
            row.put("position", row.optInt("position", -1).coerceIn(-1, 1000000))
            row.put("value", row.optLong("value").coerceIn(0L, 9007199254740991L))
            row.put("duration", row.optLong("duration").coerceIn(0L, 9007199254740991L))
            val size = row.toString().toByteArray(Charsets.UTF_8).size + 1
            if (size > remaining) break
            remaining -= size
            newest.add(row)
        }
        return JSONArray(newest.asReversed())
    }

    fun removeSearch(context: Context, owner: String, term: String?) {
        val app = context.applicationContext
        scope.launch {
            try {
                val body = JSONObject().put("action", "clear_search")
                term?.let { body.put("term", it) }
                MobsterSession.authenticated("POST", "/me/engagement", body, expectedId = owner)
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) {
                if (MobsterSession.accountId.value == owner)
                    Toast.makeText(app, "Cloud search history could not be cleared. Retry or clear cloud data in Me.", Toast.LENGTH_LONG).show()
            }
        }
    }
}
