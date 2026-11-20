package com.inzyhere.universalvideoextractor

import android.app.Activity
import android.content.Context
import androidx.credentials.CredentialManager
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import com.google.android.libraries.identity.googleid.GetGoogleIdOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.FirebaseUser
import com.google.firebase.auth.GoogleAuthProvider
import com.google.firebase.firestore.FieldValue
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.SetOptions
import kotlinx.coroutines.tasks.await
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
        val googleOption = GetGoogleIdOption.Builder()
            .setServerClientId(serverClientId)
            .setFilterByAuthorizedAccounts(false)
            .setAutoSelectEnabled(false)
            .build()
        val request = GetCredentialRequest.Builder()
            .addCredentialOption(googleOption)
            .build()
        val result = credentialManager.getCredential(activity, request)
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

        // Mirror Watch Later entries into a UID-scoped collection. IDs are stable
        // hashes of URLs, so re-syncing updates rather than duplicating videos.
        val savedCollection = userRef.collection("savedVideos")
        val localSaved = FeedEngagement.savedEntries(context)
        val localIds = localSaved.map { stableId(it.url) }.toSet()
        val existing = savedCollection.get().await()
        val batch = db.batch()
        existing.documents.filter { it.id !in localIds }.forEach { batch.delete(it.reference) }
        localSaved.forEach { entry ->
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
        if (existing.documents.isNotEmpty() || localSaved.isNotEmpty()) batch.commit().await()
    }

    fun signOut() {
        auth.signOut()
    }

    private fun stableId(value: String): String {
        val bytes = MessageDigest.getInstance("SHA-256").digest(value.toByteArray(Charsets.UTF_8))
        return bytes.joinToString("") { "%02x".format(it) }
    }
}
