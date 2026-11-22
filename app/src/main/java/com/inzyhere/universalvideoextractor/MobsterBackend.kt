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

    /**
     * Obtain a fresh Google credential and reauthenticate the current Firebase
     * identity. Destructive account operations must not rely on an old session.
     */
    suspend fun reauthenticate(context: Context): FirebaseUser {
        val current = auth.currentUser
            ?: throw IllegalStateException("Sign in to your Mobster account first.")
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
        val credential = CredentialManager.create(context).getCredential(context, request).credential
        if (credential !is CustomCredential ||
            credential.type != GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL
        ) {
            throw IllegalStateException("Google did not return a supported sign-in credential.")
        }
        val googleToken = GoogleIdTokenCredential.createFrom(credential.data)
        val firebaseCredential = GoogleAuthProvider.getCredential(googleToken.idToken, null)
        current.reauthenticate(firebaseCredential).await()
        return current
    }

    suspend fun syncProfile(user: FirebaseUser, displayName: String) {
        // The server derives UID, email and account photo from the verified Firebase token.
        // No client-supplied identity or private account fields cross the API boundary.
        require(auth.currentUser?.uid == user.uid) { "The signed-in Mobster account changed." }
        MobsterApi.syncPrivateAccountProfile()
    }

    suspend fun signOut(context: Context) {
        auth.signOut()
        runCatching {
            CredentialManager.create(context).clearCredentialState(ClearCredentialStateRequest())
        }
    }
}
