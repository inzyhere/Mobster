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
    val mediaType:String = "video", val channelUrl:String = "", val following:Boolean=false,
    val language:String = "")

internal suspend fun rankMixedPage(context: Context, items: List<FeedCandidate>, surface: String,
                                   maxRanked:Int=Int.MAX_VALUE): List<String> =
    withContext(Dispatchers.Default) {
        val hidden = FeedEngagement.hiddenCreators(context)
        val profile = FeedEngagement.profile(context, useLocalGuestHistory = true)
        // Native server-authoritative following flags are scoped to native creators.
        val followed=profile.optJSONArray("followed_creator_ids") ?: JSONArray()
        val ids=(0 until followed.length()).mapTo(linkedSetOf()) { followed.optString(it) }
        items.filter { it.provider=="Mobster" && it.following && it.creatorId.isNotBlank() }.forEach { ids.add(it.creatorId) }
        profile.put("followed_creator_ids",JSONArray(ids.toList()))
        val blocked = profile.optJSONArray("blocked_urls") ?: JSONArray()
        val blockedUrls = (0 until blocked.length()).mapTo(hashSetOf()) { blocked.optString(it) }
        val eligible = items.filterNot { it.url in blockedUrls ||
            isCreatorSuppressed(hidden, it.provider, it.creator, it.creatorId) }
        if(eligible.isEmpty()) return@withContext emptyList<String>()
        val limit=maxRanked.coerceIn(1,eligible.size)
        try {
            ensureVidzapPython(context)
            val candidates = JSONArray()
            eligible.take(limit).forEach { item ->
                candidates.put(JSONObject().put("url", item.url).put("title", item.title)
                    .put("uploader", item.creator).put("platform", item.provider)
                    .put("channel_id", item.creatorId).put("channel_url",item.channelUrl)
                    .put("media_type",item.mediaType).put("duration", item.seconds)
                    .put("language",item.language)
                    .put("view_count", item.views).put("like_count", item.likes))
            }
            val ranked = JSONArray(Python.getInstance().getModule("recommendation_engine")
                .callAttr("rank_candidates_json", candidates.toString(), profile.toString(), surface).toString())
            ((0 until ranked.length()).map { ranked.getJSONObject(it).getString("url") } +
                eligible.drop(limit).map { it.url }).distinct()
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { eligible.map { it.url } }
    }

/** Preserve displayed history, but allow newly retrieved content to compete with the unseen tail. */
internal fun planMixedHomeRanking(previous:List<String>,visible:Set<String>,available:List<String>):Pair<List<String>,List<String>> {
    val allowed=available.toHashSet()
    val prior=previous.filter { it in allowed }.distinct()
    val prefix=protectedFeedPrefix(prior,visible)
    val kept=prefix.toHashSet()
    val tail=(prior+available).distinct().filterNot { it in kept }
    return prefix to tail
}
