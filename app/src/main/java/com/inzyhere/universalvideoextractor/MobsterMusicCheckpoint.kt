package com.inzyhere.universalvideoextractor

import org.json.JSONArray
import org.json.JSONObject

/** Stores only stable track/source identities. Service encrypts this snapshot with its existing key. */
internal object MobsterMusicCheckpoint {
    fun encode(timeline: MusicTimeline<PlayerQueueItem>, owner: String?): String? {
        val all = timeline.past + timeline.current + timeline.upcoming
        if (all.any { !canPersist(it.track) }) return null // don't silently truncate the user's queue
        fun row(entry: MusicOccurrence<PlayerQueueItem>): JSONObject {
            val t = entry.track
            return JSONObject().put("id", entry.id).put("url", t.url)
                .put("title", t.title.take(300)).put("artist", t.artist.take(200))
                .put("uploader", t.uploader.take(200)).put("album", t.album.take(200))
                .put("thumbnail", t.thumbnail.takeIf { it.startsWith("https://") && MobsterSavedMusic.canStore(it) }.orEmpty())
                .put("platform", t.platform.take(80)).put("channelId", t.channelId.take(180))
        }
        fun rows(entries: List<MusicOccurrence<PlayerQueueItem>>) = JSONArray().apply { entries.forEach { put(row(it)) } }
        return JSONObject().put("owner", owner ?: JSONObject.NULL).put("current", row(timeline.current))
            .put("past", rows(timeline.past)).put("upcoming", rows(timeline.upcoming))
            .put("shuffle", timeline.shuffle).put("repeat", timeline.repeatMode)
            .put("original", JSONArray(timeline.unshuffledOrder)).put("sessionId", timeline.sessionId).toString()
    }

    private fun canPersist(track: PlayerQueueItem): Boolean =
        MobsterSavedMusic.canStore(track.url) && MobsterPlaybackRouter.youtubeVideoId(track.url) == null

    fun decode(raw: String, owner: String?): MusicTimeline<PlayerQueueItem>? = runCatching {
        if (raw.length > 1_500_000) return null
        val json = JSONObject(raw)
        val savedOwner = if (json.isNull("owner")) null else json.getString("owner")
        if (savedOwner != owner) return null
        fun row(value: JSONObject): MusicOccurrence<PlayerQueueItem> {
            val id = java.util.UUID.fromString(value.getString("id")).toString()
            val track = PlayerQueueItem(url = value.getString("url"), title = value.getString("title").take(300),
                artist = value.optString("artist").take(200), uploader = value.optString("uploader").take(200),
                album = value.optString("album").take(200), platform = value.optString("platform").take(80),
                channelId = value.optString("channelId").take(180),
                thumbnail = value.optString("thumbnail").takeIf { it.startsWith("https://") && MobsterSavedMusic.canStore(it) }.orEmpty())
            require(canPersist(track))
            return MusicOccurrence(id, track)
        }
        fun rows(name: String): List<MusicOccurrence<PlayerQueueItem>> {
            val array = json.getJSONArray(name)
            require(array.length() <= if (name == "past") 100 else 200)
            return (0 until array.length()).map { row(array.getJSONObject(it)) }
        }
        val current = row(json.getJSONObject("current"))
        val past = rows("past")
        val upcoming = rows("upcoming")
        val ids = (past + current + upcoming).map { it.id }
        require(ids.size <= 201 && ids.distinct().size == ids.size)
        val original = json.getJSONArray("original")
        require(original.length() <= 200)
        val order = (0 until original.length()).map { java.util.UUID.fromString(original.getString(it)).toString() }
        require(order.distinct().size == order.size)
        MusicTimeline(current, past, upcoming, json.getBoolean("shuffle"),
            json.getInt("repeat").also { require(it in 0..2) }, order,
            java.util.UUID.fromString(json.getString("sessionId")).toString())
    }.getOrNull()
}
