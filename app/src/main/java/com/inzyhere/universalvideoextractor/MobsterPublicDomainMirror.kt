package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.SystemClock
import com.chaquo.python.Python
import kotlinx.coroutines.*
import org.json.JSONObject
import java.net.URI

/** Optional exact, publicly declared PD/CC0 mirror. Never resolve YouTube transport. */
internal object MobsterPublicDomainMirror {
    private data class Entry(val page: String?, val expires: Long)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val lock = Any()
    private val entries = LinkedHashMap<String, Entry>(32, .75f, true)
    private val pending = mutableMapOf<String, Deferred<String?>>()

    fun exactId(url: String): String? {
        val uri = runCatching { URI(url) }.getOrNull() ?: return null
        if (!uri.scheme.equals("https", true) || uri.host?.lowercase() !in
            setOf("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be") ||
            uri.rawUserInfo != null || uri.port !in setOf(-1, 443) || uri.rawFragment != null) return null
        val parsed = Uri.parse(url)
        val id = if (uri.host.equals("youtu.be", true)) {
            uri.path.trim('/').takeIf { '/' !in it }
        } else if (uri.path == "/watch") {
            parsed.getQueryParameters("v").singleOrNull()
        } else Regex("/(?:shorts|embed)/([A-Za-z0-9_-]{11})/?")
            .matchEntire(uri.path.orEmpty())?.groupValues?.get(1)
        return id?.takeIf { it.matches(Regex("[A-Za-z0-9_-]{11}")) }
    }

    /** Check the exact original source identity and only accept a Commons file page. */
    fun verifiedPage(payload: JSONObject, id: String): String? {
        if (!payload.optBoolean("ok") || payload.optString("resolution_path") != "commons_verified_youtube_mirror" ||
            payload.optString("original_source_url") != "https://www.youtube.com/watch?v=$id" ||
            !payload.optString("mime_type").startsWith("video/") ||
            payload.optString("license").lowercase() !in setOf("public domain", "public domain mark", "pdm", "pdm 1.0", "cc0", "cc0 1.0", "cc0 1.0 universal")) return null
        val page = payload.optString("source_url")
        val uri = runCatching { Uri.parse(page) }.getOrNull() ?: return null
        return page.takeIf { uri.scheme == "https" && uri.userInfo == null && uri.port in setOf(-1, 443) &&
            uri.query == null && uri.fragment == null && MobsterPlaybackRouter.isCommonsFilePage(uri) }
    }

    /** Only explicit Watch requests may wait, with a bounded process-memory lookup.
     * A late result populates the short-lived cache; it never replaces active playback. */
    suspend fun find(context: Context, url: String): String? {
        val id = exactId(url) ?: return null
        val app = context.applicationContext
        val task = synchronized(lock) {
            entries[id]?.takeIf { it.expires > SystemClock.elapsedRealtime() }?.let { return it.page }
            pending[id] ?: if (pending.size >= 2) return null else scope.async(start = CoroutineStart.LAZY) {
                val page = try {
                    ensureVidzapPython(app)
                    val json = JSONObject(Python.getInstance().getModule("public_domain_video")
                        .callAttr("resolve_youtube_public_domain_mirror", "https://www.youtube.com/watch?v=$id").toString())
                    verifiedPage(json, id)
                } catch (cancelled: CancellationException) { throw cancelled }
                catch (_: Exception) { null }
                synchronized(lock) {
                    pending.remove(id)
                    entries[id] = Entry(page, SystemClock.elapsedRealtime() + 60_000L)
                    while (entries.size > 32) entries.remove(entries.keys.first())
                }
                page
            }.also { pending[id] = it }
        }
        task.start()
        return withTimeoutOrNull(2_500L) { task.await() }
    }

    fun eligible(request: Intent): Boolean =
        request.getStringExtra(VideoRequest.EXTRA_PLAYER_URL)?.let(::exactId) != null &&
        request.getStringExtra(VideoRequest.EXTRA_PLAYER_SURFACE) !in setOf("music", "live") &&
        request.getStringExtra(VideoRequest.EXTRA_PLAYER_CONTENT_CONTEXT).isNullOrBlank() &&
        !request.getBooleanExtra(VideoRequest.EXTRA_ATTACH_ACTIVE_VIDEO, false) &&
        !request.hasExtra(VideoRequest.EXTRA_OFFLINE_PLAYLIST_ID) &&
        !request.getBooleanExtra(VideoRequest.EXTRA_RETURN_TO_PLAYLIST, false)

    /** The actual publisher page is the native playback identity. Do not forward
     * unrelated provider headers or channel identifiers to a different origin. */
    fun rewrite(request: Intent, page: String): Intent {
        val id = request.getStringExtra(VideoRequest.EXTRA_PLAYER_URL)?.let(::exactId) ?: return request
        val uri = runCatching { Uri.parse(page) }.getOrNull() ?: return request
        if (uri.scheme != "https" || uri.userInfo != null || uri.port !in setOf(-1, 443) ||
            uri.query != null || uri.fragment != null || !MobsterPlaybackRouter.isCommonsFilePage(uri)) return request
        return Intent(request).apply {
            putExtra(VideoRequest.EXTRA_PLAYER_URL, page)
            putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, "Wikimedia Commons")
            removeExtra(VideoRequest.EXTRA_PLAYER_HEADERS)
            removeExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_ID)
            removeExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_URL)
            getStringExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON)?.let { raw ->
                putExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON, encodePlayerQueue(parsePlayerQueue(raw).filter {
                    exactId(it.url) != id && it.url != page
                }))
            }
        }
    }
}
