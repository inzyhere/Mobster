package com.inzyhere.universalvideoextractor

import android.content.Context
import androidx.credentials.ClearCredentialStateRequest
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

/**
 * Mobster-owned identity and private profile storage.
 *
 * YouTube authorization remains a separate, optional provider connection.
 * Google ID tokens are exchanged for Firebase credentials; YouTube access
 * tokens are never sent to Firebase or stored in Firestore.
 */
object MobsterBackend {
    private val auth: FirebaseAuth by lazy { FirebaseAuth.getInstance() }
    private val firestore: FirebaseFirestore by lazy { FirebaseFirestore.getInstance() }

    val currentUser: FirebaseUser?
        get() = auth.currentUser

    suspend fun signIn(context: Context): FirebaseUser {
        val webClientId = context.getString(R.string.default_web_client_id)
        require(webClientId.isNotBlank()) { "Firebase Google sign-in client ID is missing." }

        val googleOption = GetGoogleIdOption.Builder()
            .setServerClientId(webClientId)
            .setFilterByAuthorizedAccounts(false)
            .setAutoSelectEnabled(false)
            .build()
        val request = GetCredentialRequest.Builder()
            .addCredentialOption(googleOption)
            .build()
        val credentialManager = CredentialManager.create(context)
        val result = credentialManager.getCredential(context, request)
        val credential = result.credential
        if (credential !is CustomCredential ||
            credential.type != GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL
        ) {
            throw IllegalStateException("Google did not return a supported sign-in credential.")
        }

        val googleToken = GoogleIdTokenCredential.createFrom(credential.data)
        val firebaseCredential = GoogleAuthProvider.getCredential(googleToken.idToken, null)
        return auth.signInWithCredential(firebaseCredential).await().user
            ?: throw IllegalStateException("Firebase did not return a Mobster account.")
    }

    suspend fun syncProfile(user: FirebaseUser, displayName: String) {
        val cleanName = displayName.trim().take(40)
        val profile = hashMapOf<String, Any>(
            "uid" to user.uid,
            "displayName" to cleanName,
            "email" to (user.email ?: ""),
            "photoUrl" to (user.photoUrl?.toString() ?: ""),
            "schemaVersion" to 1,
            "updatedAt" to FieldValue.serverTimestamp()
        )
        val reference = firestore.collection("users").document(user.uid)
        firestore.runTransaction { transaction ->
            val existing = transaction.get(reference)
            if (!existing.exists()) {
                profile["createdAt"] = FieldValue.serverTimestamp()
            }
            transaction.set(reference, profile, SetOptions.merge())
        }.await()
    }

    suspend fun signOut(context: Context) {
        auth.signOut()
        runCatching {
            CredentialManager.create(context).clearCredentialState(ClearCredentialStateRequest())
        }
    }
}
