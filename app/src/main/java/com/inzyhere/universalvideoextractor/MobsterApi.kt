package com.inzyhere.universalvideoextractor

import android.content.Context

import com.google.firebase.auth.FirebaseAuth
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.tasks.await
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

data class MobsterPublicProfile(
    val username: String,
    val displayName: String,
    val bio: String,
    val photoPath: String,
    val relationship: String
)

data class MobsterFollowRequest(
    val username: String,
    val displayName: String,
    val requestedAt: String?
)

data class MobsterFollowInbox(val requests: List<MobsterFollowRequest>)

object MobsterApi {
    // Firebase Functions default region. The function must be deployed before requests can succeed.
    private const val BASE_URL = "https://us-central1-mobster-cac5b.cloudfunctions.net/mobsterApiV1"

    private suspend fun request(
        method: String,
        path: String,
        body: JSONObject? = null,
        forceRefreshToken: Boolean = false,
        readTimeoutMs: Int = 15_000
    ): JSONObject = withContext(Dispatchers.IO) {
        val user = FirebaseAuth.getInstance().currentUser
            ?: throw IllegalStateException("Sign in to your Mobster account first.")
        val token = user.getIdToken(forceRefreshToken).await().token
            ?: throw IllegalStateException("Could not obtain a Mobster access token.")
        val connection = (URL(BASE_URL + path).openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 10_000
            readTimeout = readTimeoutMs
            setRequestProperty("Authorization", "Bearer $token")
            setRequestProperty("Accept", "application/json")
            if (body != null) {
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
            }
        }
        try {
            if (body != null) connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            val status = connection.responseCode
            val stream = if (status in 200..299) connection.inputStream else connection.errorStream
            val raw = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            val envelope = if (raw.isBlank()) JSONObject() else JSONObject(raw)
            if (status !in 200..299) {
                val error = envelope.optJSONObject("error")
                throw IllegalStateException(error?.optString("message")?.takeIf { it.isNotBlank() }
                    ?: "Mobster request failed (HTTP $status).")
            }
            envelope.optJSONObject("data") ?: JSONObject()
        } finally {
            connection.disconnect()
        }
    }

    private fun usernamePath(username: String): String =
        URLEncoder.encode(username.trim().removePrefix("@"), "UTF-8").replace("+", "%20")

    suspend fun syncPrivateAccountProfile(): JSONObject =
        request("POST", "/v1/me/account-profile")

    /** Permanently deletes the signed-in Mobster account after server-verified recent reauthentication. */
    suspend fun deleteAccount(): JSONObject = request(
        "DELETE",
        "/v1/me/account",
        forceRefreshToken = true,
        readTimeoutMs = 130_000
    )

    suspend fun claimUsername(username: String): JSONObject =
        request("POST", "/v1/me/username", JSONObject().put("username", username))

    suspend fun myProfile(): JSONObject = request("GET", "/v1/me/profile")

    suspend fun setProfilePicture(objectPath: String): JSONObject =
        request("PUT", "/v1/me/profile-picture", JSONObject().put("objectPath", objectPath))

    suspend fun removeProfilePicture(): JSONObject =
        request("DELETE", "/v1/me/profile-picture")

    suspend fun updateProfile(
        displayName: String,
        bio: String,
        visibility: String,
        discoverable: Boolean
    ): JSONObject = request(
        "PATCH",
        "/v1/me/profile",
        JSONObject()
            .put("displayName", displayName.trim())
            .put("bio", bio.trim())
            .put("visibility", visibility)
            .put("discoverable", discoverable)
    )

    suspend fun findProfile(username: String): MobsterPublicProfile {
        val data = request("GET", "/v1/profiles/${usernamePath(username)}")
        return MobsterPublicProfile(
            username = data.optString("username"),
            displayName = data.optString("displayName"),
            bio = data.optString("bio"),
            photoPath = data.optString("photoPath"),
            relationship = data.optString("relationship", "none")
        )
    }

    suspend fun follow(username: String, follow: Boolean): String {
        val data = request(if (follow) "POST" else "DELETE",
            "/v1/profiles/${usernamePath(username)}/follow")
        return data.optString("status")
    }

    suspend fun block(username: String, blocked: Boolean) {
        request(if (blocked) "POST" else "DELETE",
            "/v1/me/blocks/${usernamePath(username)}")
    }

    suspend fun blockedUsers(): List<MobsterFollowRequest> {
        val data = request("GET", "/v1/me/blocks")
        val array = data.optJSONArray("blocked") ?: JSONArray()
        return (0 until array.length()).mapNotNull { index ->
            val item = array.optJSONObject(index) ?: return@mapNotNull null
            MobsterFollowRequest(item.optString("username"), item.optString("displayName"), null)
        }
    }

    /** Refresh a private, owner-only following snapshot without blocking feed startup. */
    suspend fun refreshFollowingRecommendations(context: Context) {
        if (FirebaseAuth.getInstance().currentUser == null ||
            !FeedEngagement.shouldRefreshFollowedCreators(context)) return
        FeedEngagement.markFollowedCreatorsRefreshAttempt(context)
        val data = request("GET", "/v1/me/following")
        val array = data.optJSONArray("followed") ?: JSONArray()
        val names = buildList {
            for (index in 0 until array.length()) {
                val item = array.optJSONObject(index) ?: continue
                item.optString("username").takeIf { it.isNotBlank() }?.let { add(it) }
                item.optString("displayName").takeIf { it.isNotBlank() }?.let { add(it) }
            }
        }.distinct().take(400)
        FeedEngagement.saveFollowedCreators(context, names)
    }

    suspend fun report(username: String, reason: String, details: String) {
        request("POST", "/v1/profiles/${usernamePath(username)}/report",
            JSONObject().put("reason", reason).put("details", details))
    }

    suspend fun recommendationModel(): JSONObject =
        request("GET", "/v1/me/recommendation-model")

    private fun cloudSafeRecommendationModel(model: JSONObject): JSONObject? {
        val cloudSafe = JSONObject(model.toString())
        val sourceWeights = cloudSafe.optJSONObject("weights") ?: return null
        val safeWeights = JSONObject()
        val fixedFeatures = setOf(
            "bias", "has_thumbnail", "query_overlap", "history_overlap",
            "negative_history_overlap", "creator_affinity", "topic_affinity",
            "freshness", "popularity", "novelty", "followed_creator",
            "friend_share_signal", "friend_like_signal", "content_quality",
            "playability", "language_match"
        )
        for (surface in listOf("home", "shorts")) {
            val source = sourceWeights.optJSONObject(surface) ?: continue
            val safe = JSONObject()
            val keys = source.keys()
            while (keys.hasNext()) {
                val key = keys.next()
                if (key in fixedFeatures || key.matches(Regex("surface:(home|shorts)")) ||
                    key.matches(Regex("duration:(unknown|short|medium|long)"))) {
                    safe.put(key, source.optDouble(key))
                }
            }
            if (safe.length() > 0) safeWeights.put(surface, safe)
        }
        if (safeWeights.length() == 0) return null
        cloudSafe.put("weights", safeWeights)
        // Device event timestamps are local watermarks, not cross-device data.
        val training = cloudSafe.optJSONObject("training") ?: JSONObject()
        for (surface in listOf("home", "shorts")) {
            training.optJSONObject(surface)?.put("last_event_at", 0L)
        }
        cloudSafe.put("training", training)
        return cloudSafe
    }

    suspend fun setRecommendationModelSync(enabled: Boolean, model: JSONObject? = null): JSONObject {
        val body = JSONObject().put("enabled", enabled)
        if (model != null) {
            // Only non-identifying aggregate weights leave the device. Lexical
            // word/creator/platform feature keys remain local even with sync consent.
            cloudSafeRecommendationModel(model)?.let { body.put("model", it) }
        }
        return request("PUT", "/v1/me/recommendation-model", body)
    }

    /** Retry an offline opt-out; the local block stays active until the cloud tombstone is confirmed. */
    suspend fun retryCloudLearningRevocation(context: Context) {
        val uid = FirebaseAuth.getInstance().currentUser?.uid ?: return
        if (!FeedEngagement.hasPendingCloudRevocation(context)) return
        setRecommendationModelSync(false, null)
        FeedEngagement.setCloudLearningSyncEnabled(
            context, false, uid, blockLocallyOnDisable = false
        )
        FeedEngagement.setCloudRevocationPending(context, false, uid)
    }

    /** Fetch account-level consent so a new signed-in device honors the owner's existing choice. */
    suspend fun refreshCloudLearningConsent(context: Context) {
        val uid = FirebaseAuth.getInstance().currentUser?.uid ?: return
        if (!FeedEngagement.shouldRefreshCloudSyncConsent(context)) return
        FeedEngagement.markCloudConsentCheckAttempt(context, uid)
        val remote = recommendationModel()
        if (remote.optBoolean("configured")) {
            val enabled = remote.optBoolean("enabled")
            FeedEngagement.setCloudLearningSyncEnabled(
                context, enabled, uid, blockLocallyOnDisable = false
            )
            if (!enabled) FeedEngagement.setCloudRevocationPending(context, false, uid)
        } else {
            FeedEngagement.markCloudConsentChecked(context, uid)
            if (FeedEngagement.hasPendingCloudRevocation(context)) {
                FeedEngagement.setCloudRevocationPending(context, false, uid)
            }
        }
    }

    /** Sync only the bounded model snapshot; raw watch/search events never leave the device. */
    suspend fun syncRecommendationModel(context: Context) {
        if (!FeedEngagement.cloudLearningSyncEnabled(context) ||
            !FeedEngagement.shouldAttemptCloudModelSync(context)) return
        FeedEngagement.markCloudModelSyncAttempt(context)
        val remote = recommendationModel()
        val local = FeedEngagement.localAdaptiveRankerModel(context)
        if (!remote.optBoolean("enabled")) {
            if (remote.optBoolean("configured")) {
                // A revocation from another device must not be silently re-enabled.
                FeedEngagement.setCloudLearningSyncEnabled(
                    context, false, FirebaseAuth.getInstance().currentUser?.uid,
                    blockLocallyOnDisable = false
                )
            } else {
                setRecommendationModelSync(true, local)
            }
            FeedEngagement.markCloudModelSyncSuccess(context)
            return
        }
        val cloud = remote.optJSONObject("model")
        val localTime = local?.optString("trained_at").orEmpty()
        val cloudTime = cloud?.optString("trained_at").orEmpty()
        when {
            cloud != null && (local == null || cloudTime > localTime) -> {
                FeedEngagement.importAdaptiveRankerModel(context, cloud)
            }
            local != null && (cloud == null || localTime > cloudTime) -> {
                setRecommendationModelSync(true, local)
            }
        }
        FeedEngagement.markCloudModelSyncSuccess(context)
    }

    suspend fun publishRecommendationModelIfPromoted(context: Context, model: JSONObject?) {
        if (!FeedEngagement.cloudLearningSyncEnabled(context) ||
            !FeedEngagement.shouldAttemptCloudModelSync(context) || model == null) return
        val training = model.optJSONObject("training") ?: return
        val changed = listOf("home", "shorts").any { surface ->
            training.optJSONObject(surface)?.optBoolean("updated") == true
        }
        if (changed) {
            FeedEngagement.markCloudModelSyncAttempt(context)
            setRecommendationModelSync(true, model)
            FeedEngagement.markCloudModelSyncSuccess(context)
        }
    }

    suspend fun followInbox(): MobsterFollowInbox {
        val data = request("GET", "/v1/me/follow-requests")
        val array: JSONArray = data.optJSONArray("requests") ?: JSONArray()
        val requests = (0 until array.length()).mapNotNull { index ->
            val item = array.optJSONObject(index) ?: return@mapNotNull null
            MobsterFollowRequest(
                username = item.optString("username"),
                displayName = item.optString("displayName"),
                requestedAt = item.optString("requestedAt").takeIf(String::isNotBlank)
            )
        }
        return MobsterFollowInbox(requests)
    }

    suspend fun respondToFollowRequest(username: String, accept: Boolean) {
        request("POST", "/v1/me/follow-requests/${usernamePath(username)}/${if (accept) "accept" else "decline"}")
    }
}
