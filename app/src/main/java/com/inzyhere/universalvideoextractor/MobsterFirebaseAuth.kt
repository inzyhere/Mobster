package com.inzyhere.universalvideoextractor

import android.app.Activity
import android.content.Context
import androidx.credentials.CredentialManager
import androidx.credentials.ClearCredentialStateRequest
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import com.google.android.libraries.identity.googleid.GetSignInWithGoogleOption
import com.google.android.libraries.identity.googleid.GetGoogleIdOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.FirebaseUser
import com.google.firebase.auth.GoogleAuthProvider
import com.google.firebase.firestore.FieldValue
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.SetOptions
import kotlinx.coroutines.tasks.await
import org.json.JSONArray
import java.security.MessageDigest

/**
 * Google identity for Mobster. This deliberately does not request YouTube scopes:
 * YouTube account authorization is a separate, explicit consent flow.
 */
object MobsterFirebaseAuth {
    private val auth: FirebaseAuth by lazy { FirebaseAuth.getInstance() }

    fun currentUser(): FirebaseUser? = auth.currentUser

    suspend fun signIn(activity: Activity, context: Context): FirebaseUser {
        val serverClientId = context.getString(R.string.default_web_client_id)
        require(serverClientId.isNotBlank()) { "Firebase Web OAuth client ID is missing." }

        val credentialManager = CredentialManager.create(context)
        // Explicit sign-in option always opens the Google account chooser, including
        // first-time users who have no previously authorized credential on this device.
        // GetGoogleIdOption(filterByAuthorizedAccounts=false) can still return
        // NoCredentialException on fresh devices before showing an account picker.
        val signInRequest = GetCredentialRequest.Builder()
            .addCredentialOption(GetSignInWithGoogleOption.Builder(serverClientId).build())
            .build()
        // A subset of Play Services versions can fail the dedicated Sign in
        // with Google flow with status 16 ("Account reauth failed"). Clear the
        // stale provider state, retry once, then use the standard Google ID
        // option with account filtering disabled as a compatibility fallback.
        val result = try {
            credentialManager.getCredential(activity, signInRequest)
        } catch (firstError: Exception) {
            val isReauthFailure = firstError.toString().contains("Account reauth failed", ignoreCase = true) ||
                firstError.toString().contains("status code: 16", ignoreCase = true) ||
                firstError.toString().contains("error code 16", ignoreCase = true)
            if (!isReauthFailure) throw firstError
            runCatching {
                credentialManager.clearCredentialState(ClearCredentialStateRequest())
            }
            try {
                credentialManager.getCredential(activity, signInRequest)
            } catch (_: Exception) {
                val fallbackOption = GetGoogleIdOption.Builder()
                    .setServerClientId(serverClientId)
                    .setFilterByAuthorizedAccounts(false)
                    .setAutoSelectEnabled(false)
                    .build()
                val fallbackRequest = GetCredentialRequest.Builder()
                    .addCredentialOption(fallbackOption)
                    .build()
                credentialManager.getCredential(activity, fallbackRequest)
            }
        }
        val credential = result.credential
        if (credential !is CustomCredential ||
            credential.type != GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL
        ) {
            throw IllegalStateException("Google did not return a valid sign-in credential.")
        }

        val googleToken = GoogleIdTokenCredential.createFrom(credential.data)
        val firebaseCredential = GoogleAuthProvider.getCredential(googleToken.idToken, null)
        val user = auth.signInWithCredential(firebaseCredential).await().user
            ?: throw IllegalStateException("Firebase did not return a signed-in user.")

        syncLocalLibrary(context, user)
        return user
    }

    suspend fun syncLocalLibrary(context: Context, user: FirebaseUser = auth.currentUser
        ?: throw IllegalStateException("Sign in before syncing.")) {
        val db = FirebaseFirestore.getInstance()
        val userRef = db.collection("users").document(user.uid)
        userRef.set(
            mapOf(
                "uid" to user.uid,
                "displayName" to (user.displayName ?: "Mobster user"),
                "email" to user.email,
                "photoUrl" to user.photoUrl?.toString(),
                "provider" to "google",
                "updatedAt" to FieldValue.serverTimestamp()
            ),
            SetOptions.merge()
        ).await()

        // The device's own engagement model becomes the initial cloud profile.
        userRef.collection("private").document("recommendations").set(
            mapOf(
                "profileJson" to FeedEngagement.profile(context).toString(),
                "updatedAt" to FieldValue.serverTimestamp()
            ),
            SetOptions.merge()
        ).await()

        // Import this device's bounded event history when the user first connects
        // or returns. Chunk writes to stay below Firestore's 500-write batch limit.
        val eventJson = context.getSharedPreferences("mobster_engagement", Context.MODE_PRIVATE)
            .getString("events", "[]") ?: "[]"
        val events = JSONArray(eventJson)
        val historyRows = mutableListOf<Pair<String, Map<String, Any>>>()
        val syncTypes = setOf("watch_start", "watch_duration", "watch_complete", "replay", "search", "like", "dislike", "save", "unsave")
        for (index in 0 until events.length()) {
            val event = events.optJSONObject(index) ?: continue
            val type = event.optString("type")
            if (type !in syncTypes) continue
            val url = event.optString("url")
            val at = event.optLong("at")
            val id = stableId("$type|$url|$at|$index")
            historyRows += id to mapOf(
                "type" to type,
                "url" to url,
                "title" to event.optString("title"),
                "creator" to event.optString("creator"),
                "platform" to event.optString("platform"),
                "topic" to event.optString("topic"),
                "value" to event.optLong("value"),
                "at" to at
            )
        }
        historyRows.chunked(400).forEach { chunk ->
            val historyBatch = db.batch()
            chunk.forEach { (id, data) ->
                historyBatch.set(userRef.collection("history").document(id), data, SetOptions.merge())
            }
            historyBatch.commit().await()
        }

        // Restore account watch history before merging this device's local entries.
        val cloudWatchHistory = userRef.collection("history")
            .whereEqualTo("type", "watch_history").get().await()
        cloudWatchHistory.documents.forEach { document ->
            val data = document.data ?: return@forEach
            val url = data["url"] as? String ?: return@forEach
            WatchHistoryStore.importFromCloud(context, WatchHistoryEntry(
                url = url,
                title = data["title"] as? String ?: "Video",
                thumbnail = data["thumbnail"] as? String ?: "",
                uploader = data["creator"] as? String ?: "",
                platform = data["platform"] as? String ?: "Video",
                watchedAt = (data["at"] as? Number)?.toLong() ?: 0L
            ))
        }
        val localWatchHistory = WatchHistoryStore.all(context)
        localWatchHistory.chunked(400).forEach { chunk ->
            val batch = db.batch()
            chunk.forEach { entry ->
                val id = stableId("watch_history|" + entry.url)
                batch.set(userRef.collection("history").document(id), mapOf(
                    "type" to "watch_history",
                    "url" to entry.url,
                    "title" to entry.title,
                    "thumbnail" to entry.thumbnail,
                    "creator" to entry.uploader,
                    "platform" to entry.platform,
                    "at" to entry.watchedAt
                ), SetOptions.merge())
            }
            batch.commit().await()
        }

        // Mirror Watch Later entries into a UID-scoped collection. IDs are stable
        // hashes of URLs, so re-syncing updates rather than duplicating videos.
        val savedCollection = userRef.collection("savedVideos")
        val existing = savedCollection.get().await()
        // Pull cloud entries first, then merge local entries. Never clear a cloud
        // library just because a newly signed-in device has an empty local cache.
        existing.documents.forEach { document ->
            val data = document.data ?: return@forEach
            val url = data["url"] as? String ?: return@forEach
            FeedEngagement.importSavedFromCloud(
                context,
                url,
                data["title"] as? String ?: "Video",
                data["creator"] as? String ?: "",
                data["platform"] as? String ?: "Video",
                data["savedAt"] as? Long ?: 0L
            )
        }
        val localSaved = FeedEngagement.savedEntries(context)
        localSaved.chunked(400).forEach { chunk ->
            val batch = db.batch()
            chunk.forEach { entry ->
                val id = stableId(entry.url)
                batch.set(savedCollection.document(id), mapOf(
                    "url" to entry.url,
                    "title" to entry.title,
                    "creator" to entry.uploader,
                    "platform" to entry.platform,
                    "savedAt" to entry.watchedAt,
                    "updatedAt" to FieldValue.serverTimestamp()
                ), SetOptions.merge())
            }
            batch.commit().await()
        }
    }

    fun syncEngagementEvent(
        context: Context,
        type: String,
        url: String,
        title: String,
        creator: String,
        platform: String,
        topic: String,
        value: Long,
        at: Long
    ) {
        if (type !in setOf("watch_start", "watch_duration", "watch_complete", "replay", "search", "like", "dislike", "save", "unsave")) return
        val user = auth.currentUser ?: return
        val data = mapOf(
            "type" to type,
            "url" to url,
            "title" to title,
            "creator" to creator,
            "platform" to platform,
            "topic" to topic,
            "value" to value,
            "at" to at
        )
        runCatching {
            val userRef = FirebaseFirestore.getInstance().collection("users").document(user.uid)
            userRef.collection("history").document(stableId("$type|$url|$at"))
                .set(data, SetOptions.merge())
            if (type == "unsave") {
                userRef.collection("savedVideos").document(stableId(url)).delete()
            }
        }
    }

    fun syncWatchHistoryEntry(context: Context, entry: WatchHistoryEntry) {
        val user = auth.currentUser ?: return
        if (!entry.url.startsWith("https://") && !entry.url.startsWith("http://")) return
        val data = mapOf(
            "type" to "watch_history",
            "url" to entry.url,
            "title" to entry.title,
            "thumbnail" to entry.thumbnail,
            "creator" to entry.uploader,
            "platform" to entry.platform,
            "at" to entry.watchedAt
        )
        FirebaseFirestore.getInstance().collection("users").document(user.uid)
            .collection("history").document(stableId("watch_history|" + entry.url))
            .set(data, SetOptions.merge())
    }

    fun removeCloudWatchHistory(url: String) {
        val user = auth.currentUser ?: return
        FirebaseFirestore.getInstance().collection("users").document(user.uid)
            .collection("history").document(stableId("watch_history|" + url)).delete()
    }

    fun clearCloudWatchHistory() {
        val user = auth.currentUser ?: return
        val collection = FirebaseFirestore.getInstance().collection("users").document(user.uid)
            .collection("history")
        collection.whereEqualTo("type", "watch_history").get()
            .addOnSuccessListener { snapshot ->
                snapshot.documents.chunked(400).forEach { chunk ->
                    val batch = FirebaseFirestore.getInstance().batch()
                    chunk.forEach { batch.delete(it.reference) }
                    batch.commit()
                }
            }
    }

    suspend fun signOut(context: Context) {
        auth.signOut()
        // Firebase sign-out alone does not clear Google's cached credential
        // selection state. Clear both sessions so the next account selection
        // does not enter a stale AccountReauth flow.
        runCatching {
            CredentialManager.create(context)
                .clearCredentialState(ClearCredentialStateRequest())
        }
    }

    private fun stableId(value: String): String {
        val bytes = MessageDigest.getInstance("SHA-256").digest(value.toByteArray(Charsets.UTF_8))
        return bytes.joinToString("") { "%02x".format(it) }
    }
}
