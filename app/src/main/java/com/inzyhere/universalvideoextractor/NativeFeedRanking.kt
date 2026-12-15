package com.inzyhere.universalvideoextractor

import android.content.Context
import com.chaquo.python.Python
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/** Keep account history on device. The server's ranked candidates enter the
 * same local model as provider videos. Never send grants to the ranker. */
internal data class FeedCandidate(val url: String, val title: String, val creator: String,
    val provider: String, val creatorId: String, val seconds: Int, val views: Long, val likes: Long,
    val mediaType:String = "video", val channelUrl:String = "")

internal suspend fun rankMixedPage(context: Context, items: List<FeedCandidate>, surface: String): List<String> =
    withContext(Dispatchers.Default) {
        val hidden = FeedEngagement.hiddenCreators(context)
        val profile = FeedEngagement.profile(context)
        val blocked = profile.optJSONArray("blocked_urls") ?: JSONArray()
        val blockedUrls = (0 until blocked.length()).mapTo(hashSetOf()) { blocked.optString(it) }
        val eligible = items.filterNot { it.url in blockedUrls ||
            isCreatorSuppressed(hidden, it.provider, it.creator, it.creatorId) }
        try {
            ensureVidzapPython(context)
            val candidates = JSONArray()
            eligible.forEach { item ->
                candidates.put(JSONObject().put("url", item.url).put("title", item.title)
                    .put("uploader", item.creator).put("platform", item.provider)
                    .put("channel_id", item.creatorId).put("channel_url",item.channelUrl)
                    .put("media_type",item.mediaType).put("duration", item.seconds)
                    .put("view_count", item.views).put("like_count", item.likes))
            }
            val ranked = JSONArray(Python.getInstance().getModule("recommendation_engine")
                .callAttr("rank_candidates_json", candidates.toString(), profile.toString(), surface).toString())
            (0 until ranked.length()).map { ranked.getJSONObject(it).getString("url") }.distinct()
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { eligible.map { it.url } }
    }
