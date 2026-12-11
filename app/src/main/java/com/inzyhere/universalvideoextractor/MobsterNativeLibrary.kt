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
    private data class HistoryWrite(val context: Context, val owner: String, val body: JSONObject)
    private val queue = Channel<HistoryWrite>(32)

    init {
        scope.launch {
            for (write in queue) {
                if (MobsterSession.accountId.value != write.owner) continue
                try {
                    change(write.owner, "history", write.body)
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    if (MobsterSession.accountId.value == write.owner)
                        Toast.makeText(write.context, "Watch history could not sync.", Toast.LENGTH_SHORT).show()
                }
            }
        }
    }

    suspend fun page(owner: String, kind: String, cursor: String? = null): Page {
        require(kind in kinds)
        val query = "?limit=50" + (cursor?.let { "&cursor=" + Uri.encode(it) } ?: "")
        val response = MobsterSession.authenticated("GET", "/me/library/" + kind + query, expectedId = owner)
        val rows = response.getJSONArray("items")
        val entries = List(rows.length()) { i ->
            val item = rows.getJSONObject(i)
            WatchHistoryEntry(url = item.getString("url"), title = item.getString("title"),
                thumbnail = item.optString("thumbnail"), uploader = item.optString("uploader"),
                platform = item.optString("platform", "Video"), watchedAt = item.getLong("watchedAt"))
        }
        return Page(entries, if (response.isNull("nextCursor")) null else response.getString("nextCursor"))
    }

    suspend fun change(owner: String, kind: String, body: JSONObject) {
        require(kind in kinds)
        writes.withLock {
            MobsterSession.authenticated("POST", "/me/library/" + kind, body, expectedId = owner)
            if (MobsterSession.accountId.value == owner) revision.value++
        }
    }

    fun recordHistory(context: Context, owner: String, entry: WatchHistoryEntry) {
        changeHistory(context, owner, JSONObject().put("action", "put").put("url", entry.url)
            .put("title", entry.title.take(300)).put("thumbnail", entry.thumbnail.take(2048)
                .takeIf { it.startsWith("https://") || it.startsWith("http://") }.orEmpty())
            .put("uploader", entry.uploader.take(200)).put("platform", entry.platform.take(80)))
    }

    fun changeHistory(context: Context, owner: String, body: JSONObject) {
        if (MobsterSession.accountId.value != owner) return
        val app = context.applicationContext
        if (queue.trySend(HistoryWrite(app, owner, body)).isFailure) {
            scope.launch { Toast.makeText(app, "Watch history sync is busy.", Toast.LENGTH_SHORT).show() }
        }
    }
}
