package com.inzyhere.universalvideoextractor

import android.app.Activity
import androidx.credentials.CreatePublicKeyCredentialRequest
import androidx.credentials.CreatePublicKeyCredentialResponse
import androidx.credentials.CredentialManager
import androidx.credentials.GetCredentialRequest
import androidx.credentials.GetPublicKeyCredentialOption
import androidx.credentials.PublicKeyCredential
import org.json.JSONObject

internal class MobsterAccountClient(private val activity: Activity) {
    private val credentials = CredentialManager.create(activity)

    private suspend fun register(options: JSONObject): JSONObject {
        val request = CreatePublicKeyCredentialRequest(options.getJSONObject("publicKey").toString())
        val created = credentials.createCredential(activity, request) as? CreatePublicKeyCredentialResponse
            ?: throw AccountError(400, "Your device could not create the passkey.")
        return JSONObject().put("challengeId", options.getString("challengeId"))
            .put("credential", JSONObject(created.registrationResponseJson))
    }

    suspend fun signUp(legacyToken: String? = null): JSONObject {
        val options = if (legacyToken == null)
            MobsterSession.call("POST", "/auth/accounts", JSONObject().put("credentialMethod", "passkey"))
        else MobsterSession.call("POST", "/auth/passkeys/migration/options", JSONObject(), legacyToken)
        val path = if (legacyToken == null) "/auth/passkeys/signup/verify" else "/auth/passkeys/migration/verify"
        return MobsterSession.call("POST", path, register(options), legacyToken)
    }

    // Fetch current legacy proof again after the credential UI returns.
    // The server independently checks recency and binds the challenge to the
    // same existing UUID; this flow cannot create a second Mobster account.
    suspend fun migrate(tokenProvider: suspend () -> String): JSONObject {
        val options = MobsterSession.call("POST", "/auth/passkeys/migration/options", JSONObject(), tokenProvider())
        val credential = register(options)
        return MobsterSession.call("POST", "/auth/passkeys/migration/verify", credential, tokenProvider())
    }

    suspend fun passkeySignIn(): JSONObject {
        val options = MobsterSession.call("POST", "/auth/passkeys/authentication/options", JSONObject())
        val option = GetPublicKeyCredentialOption(options.getJSONObject("publicKey").toString())
        val reply = credentials.getCredential(activity, GetCredentialRequest(listOf(option))).credential as? PublicKeyCredential
            ?: throw AccountError(401, "Choose a Mobster passkey.")
        val body = JSONObject().put("challengeId", options.getString("challengeId"))
            .put("credential", JSONObject(reply.authenticationResponseJson))
        return MobsterSession.call("POST", "/auth/passkeys/authentication/verify", body)
    }

    suspend fun passwordSignUp(username: String, password: String): JSONObject =
        MobsterSession.call("POST", "/auth/accounts", JSONObject()
            .put("credentialMethod", "password").put("username", username.trim().lowercase(java.util.Locale.ROOT))
            .put("password", password))

    suspend fun passwordSignIn(username: String, password: String): JSONObject =
        MobsterSession.call("POST", "/auth/username-sessions", JSONObject().put("username", username).put("password", password))

    suspend fun confirm(proof: JSONObject, accountId: String) {
        val token = proof.getString("accessToken")
        if (proof.getString("accountId") != accountId) {
            MobsterSession.call("POST", "/auth/logout", JSONObject(), token)
            throw AccountError(401, "Choose a credential for this account.")
        }
        MobsterSession.authenticated("POST", "/auth/confirm", JSONObject().put("proofToken", token), accountId)
    }

    suspend fun addPasskey(accountId: String) {
        val options = MobsterSession.authenticated("POST", "/auth/passkeys/registration/options", JSONObject(), accountId)
        MobsterSession.authenticated("POST", "/auth/passkeys/registration/verify", register(options), accountId)
    }
}
