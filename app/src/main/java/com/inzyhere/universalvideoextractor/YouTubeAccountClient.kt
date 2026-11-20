package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

data class YouTubePlaylistSummary(
    val id: String,
    val title: String,
    val videoCount: Int
)

data class YouTubeSubscriptionSummary(
    val channelId: String,
    val title: String
)

data class YouTubeLikedVideoSummary(
    val videoId: String,
    val title: String,
    val channelTitle: String
)

data class YouTubeAccountSnapshot(
    val channelId: String,
    val channelTitle: String,
    val subscriberCount: String,
    val videoCount: String,
    val viewCount: String,
    val playlists: List<YouTubePlaylistSummary>,
    val subscriptions: List<YouTubeSubscriptionSummary>,
    val likedVideos: List<YouTubeLikedVideoSummary>
)

/**
 * Read-only integration with the official YouTube Data API.
 * OAuth access tokens are short-lived and are deliberately never persisted by Mobster.
 */
object YouTubeAccountClient {
    const val READ_ONLY_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
    private const val API_BASE = "https://www.googleapis.com/youtube/v3/"

    suspend fun loadAccount(accessToken: String): YouTubeAccountSnapshot = withContext(Dispatchers.IO) {
        require(accessToken.isNotBlank()) { "YouTube authorization did not return an access token." }

        val channelResponse = get("channels", mapOf(
            "part" to "snippet,statistics,contentDetails",
            "mine" to "true",
            "maxResults" to "1"
        ), accessToken)
        val channel = channelResponse.optJSONArray("items")?.optJSONObject(0)
            ?: throw IllegalStateException("This Google account does not have an accessible YouTube channel.")
        val channelSnippet = channel.optJSONObject("snippet") ?: JSONObject()
        val channelStats = channel.optJSONObject("statistics") ?: JSONObject()

        val playlists = getAllItems("playlists", mapOf(
            "part" to "snippet,contentDetails",
            "mine" to "true",
            "maxResults" to "50"
        ), accessToken).map { item ->
            val snippet = item.optJSONObject("snippet") ?: JSONObject()
            val details = item.optJSONObject("contentDetails") ?: JSONObject()
            YouTubePlaylistSummary(
                id = item.optString("id"),
                title = snippet.optString("title", "Untitled playlist"),
                videoCount = details.optInt("itemCount")
            )
        }

        val subscriptions = getAllItems("subscriptions", mapOf(
            "part" to "snippet",
            "mine" to "true",
            "maxResults" to "50"
        ), accessToken).map { item ->
            val snippet = item.optJSONObject("snippet") ?: JSONObject()
            val resource = snippet.optJSONObject("resourceId") ?: JSONObject()
            YouTubeSubscriptionSummary(
                channelId = resource.optString("channelId"),
                title = snippet.optString("title", "YouTube channel")
            )
        }

        // Ask the authenticated channel resource for its real liked-videos
        // playlist ID. Never hardcode LL: special playlist IDs are not stable
        // substitutes for the ID returned for this channel.
        val likesPlaylistId = channel.optJSONObject("contentDetails")
            ?.optJSONObject("relatedPlaylists")
            ?.optString("likes")
            ?.takeIf { it.isNotBlank() }
        val likedVideos = if (likesPlaylistId == null) {
            emptyList()
        } else {
            getAllItems("playlistItems", mapOf(
                "part" to "snippet,contentDetails",
                "playlistId" to likesPlaylistId,
                "maxResults" to "50"
            ), accessToken).map { item ->
                val snippet = item.optJSONObject("snippet") ?: JSONObject()
                val details = item.optJSONObject("contentDetails") ?: JSONObject()
                YouTubeLikedVideoSummary(
                    videoId = details.optString("videoId"),
                    title = snippet.optString("title", "YouTube video"),
                    channelTitle = snippet.optString("videoOwnerChannelTitle")
                )
            }.filter { it.videoId.isNotBlank() }
        }

        YouTubeAccountSnapshot(
            channelId = channel.optString("id"),
            channelTitle = channelSnippet.optString("title", "YouTube channel"),
            subscriberCount = channelStats.optString("subscriberCount", "Hidden"),
            videoCount = channelStats.optString("videoCount", "0"),
            viewCount = channelStats.optString("viewCount", "0"),
            playlists = playlists,
            subscriptions = subscriptions,
            likedVideos = likedVideos
        )
    }

    private fun getAllItems(
        path: String,
        parameters: Map<String, String>,
        accessToken: String
    ): List<JSONObject> {
        val results = mutableListOf<JSONObject>()
        var pageToken: String? = null
        do {
            val pageParameters = parameters.toMutableMap()
            pageToken?.let { pageParameters["pageToken"] = it }
            val response = get(path, pageParameters, accessToken)
            val items = response.optJSONArray("items")
            if (items != null) {
                for (index in 0 until items.length()) {
                    items.optJSONObject(index)?.let(results::add)
                }
            }
            pageToken = response.optString("nextPageToken").takeIf { it.isNotBlank() }
        } while (pageToken != null)
        return results
    }

    private fun get(path: String, parameters: Map<String, String>, accessToken: String): JSONObject {
        val query = parameters.entries.joinToString("&") { (key, value) ->
            "${encode(key)}=${encode(value)}"
        }
        val connection = (URL(API_BASE + path + "?" + query).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 15_000
            readTimeout = 20_000
            setRequestProperty("Authorization", "Bearer $accessToken")
            setRequestProperty("Accept", "application/json")
        }
        try {
            val status = connection.responseCode
            val stream = if (status in 200..299) connection.inputStream else connection.errorStream
            val body = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (status !in 200..299) {
                val error = runCatching {
                    JSONObject(body).optJSONObject("error")?.optString("message")
                }.getOrNull().orEmpty()
                throw IllegalStateException(
                    if (error.isNotBlank()) "YouTube API error ($status): $error"
                    else "YouTube API request failed ($status)."
                )
            }
            return JSONObject(body)
        } finally {
            connection.disconnect()
        }
    }

    private fun encode(value: String): String =
        URLEncoder.encode(value, Charsets.UTF_8.name())

}
