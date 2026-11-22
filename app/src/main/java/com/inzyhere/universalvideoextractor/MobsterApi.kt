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
        body: JSONObject? = null
    ): JSONObject = withContext(Dispatchers.IO) {
        val user = FirebaseAuth.getInstance().currentUser
            ?: throw IllegalStateException("Sign in to your Mobster account first.")
        val token = user.getIdToken(false).await().token
            ?: throw IllegalStateException("Could not obtain a Mobster access token.")
        val connection = (URL(BASE_URL + path).openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 10_000
            readTimeout = 15_000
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

    suspend fun claimUsername(username: String): JSONObject =
        request("POST", "/v1/me/username", JSONObject().put("username", username))

    suspend fun myProfile(): JSONObject = request("GET", "/v1/me/profile")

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
            "freshness", "popularity", "novelty"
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
            val cloudSafe = JSONObject(model.toString())
            val sourceWeights = cloudSafe.optJSONObject("weights") ?: JSONObject()
            val safeWeights = JSONObject()
            val fixedFeatures = setOf(
                "bias", "has_thumbnail", "query_overlap", "history_overlap",
                "negative_history_overlap", "creator_affinity", "topic_affinity",
                "freshness", "popularity", "novelty"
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
            if (safeWeights.length() == 0) return@let
            cloudSafe.put("weights", safeWeights)
            // Device event timestamps are local watermarks, not cross-device data.
            val training = cloudSafe.optJSONObject("training") ?: JSONObject()
            for (surface in listOf("home", "shorts")) {
                training.optJSONObject(surface)?.put("last_event_at", 0L)
            }
            cloudSafe.put("training", training)
            body.put("model", cloudSafe)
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
            FeedEngagement.setCloudLearningSyncEnabled(context, enabled, uid)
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
