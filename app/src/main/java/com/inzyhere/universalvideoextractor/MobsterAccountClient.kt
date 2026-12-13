package com.inzyhere.universalvideoextractor

import android.app.Activity
import android.content.pm.PackageManager
import android.util.Log
import androidx.credentials.exceptions.CreateCredentialException
import androidx.credentials.exceptions.CreateCredentialCancellationException
import androidx.credentials.exceptions.GetCredentialException
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.NoCredentialException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.net.URL
import java.security.MessageDigest
import javax.net.ssl.HttpsURLConnection
import org.json.JSONArray
import androidx.credentials.CreatePublicKeyCredentialRequest
import androidx.credentials.CreatePublicKeyCredentialResponse
import androidx.credentials.CredentialManager
import androidx.credentials.GetCredentialRequest
import androidx.credentials.GetPublicKeyCredentialOption
import androidx.credentials.PublicKeyCredential
import org.json.JSONObject

internal class MobsterAccountClient(private val activity: Activity) {
    private val credentials = CredentialManager.create(activity)

    // Only diagnose the public association after a provider error. Never
    // send credentials, tokens or challenge data to the relying-party host.
    private suspend fun associationProblem(publicKey: JSONObject): String? = withContext(Dispatchers.IO) {
        val rp = publicKey.optJSONObject("rp")?.optString("id") ?: publicKey.optString("rpId")
        if (!rp.matches(Regex("[A-Za-z0-9.-]+")) || !rp.contains('.')) return@withContext null
        try {
            val info = activity.packageManager.getPackageInfo(activity.packageName, PackageManager.GET_SIGNING_CERTIFICATES)
            val signers = info.signingInfo?.apkContentsSigners.orEmpty().map { signature ->
                MessageDigest.getInstance("SHA-256").digest(signature.toByteArray())
                    .joinToString(":") { "%02X".format(it.toInt() and 0xff) }
            }.toSet()
            if (signers.isEmpty()) return@withContext null
            val http = URL("https://$rp/.well-known/assetlinks.json").openConnection() as HttpsURLConnection
            try {
                http.instanceFollowRedirects = false
                http.connectTimeout = 4000
                http.readTimeout = 4000
                val status = http.responseCode
                if (status in 300..399 || status == 404)
                    return@withContext "The passkey domain's Android association is missing or redirects."
                if (status != 200) return@withContext null
                if (http.contentType?.substringBefore(';')?.trim()?.equals("application/json", true) != true)
                    return@withContext "The passkey domain's Android association has an invalid content type."
                val payload = http.inputStream.bufferedReader().use { reader ->
                    val chars = CharArray(4096)
                    val result = StringBuilder()
                    while (true) {
                        val count = reader.read(chars)
                        if (count < 0) break
                        if (result.length + count > 65536) return@withContext null
                        result.append(chars, 0, count)
                    }
                    JSONArray(result.toString())
                }
                val associated = (0 until payload.length()).any { i ->
                    val entry = payload.optJSONObject(i) ?: return@any false
                    val target = entry.optJSONObject("target") ?: return@any false
                    val relations = entry.optJSONArray("relation") ?: return@any false
                    val fingerprints = target.optJSONArray("sha256_cert_fingerprints") ?: return@any false
                    target.optString("namespace") == "android_app" &&
                        target.optString("package_name") == activity.packageName &&
                        (0 until relations.length()).any { relations.optString(it) == "delegate_permission/common.get_login_creds" } &&
                        signers.all { signer -> (0 until fingerprints.length()).any { fingerprints.optString(it).equals(signer, true) } }
                }
                // An include can refer to another statement list. Do not
                // report a definite mismatch when we have not resolved it.
                val hasInclude = (0 until payload.length()).any { payload.optJSONObject(it)?.has("include") == true }
                if (associated || hasInclude) null else "This app signing certificate is not listed in the passkey domain's Android association."
            } finally { http.disconnect() }
        } catch (_: Exception) { null }
    }

    private suspend fun providerError(operation: String, publicKey: JSONObject, error: Exception): AccountError {
        // Class names only: never log provider messages, responses or credentials.
        Log.w("MobsterPasskey", "$operation: ${error.javaClass.simpleName}")
        val association = associationProblem(publicKey)
        return AccountError(400, association ?: "Could not $operation on this device. Check your password manager and screen lock, or try another credential provider.")
    }

    private suspend fun register(options: JSONObject): JSONObject {
        val publicKey = options.getJSONObject("publicKey")
        val request = CreatePublicKeyCredentialRequest(publicKey.toString())
        val created = try {
            credentials.createCredential(activity, request) as? CreatePublicKeyCredentialResponse
        } catch (error: CreateCredentialCancellationException) { throw error }
        catch (error: CreateCredentialException) { throw providerError("create a passkey", publicKey, error) }
        if (created == null) throw AccountError(400, "Your device did not return a newly created passkey.")
        Log.i("MobsterPasskey", "Credential created; preparing server verification")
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

    suspend fun passkeySignIn(username: String? = null): JSONObject {
        val requestBody = JSONObject().apply { if (!username.isNullOrBlank()) put("username", username) }
        val options = MobsterSession.call("POST", "/auth/passkeys/authentication/options", requestBody)
        val publicKey = options.getJSONObject("publicKey")
        val option = GetPublicKeyCredentialOption(publicKey.toString())
        val reply = try {
            credentials.getCredential(activity, GetCredentialRequest(listOf(option))).credential as? PublicKeyCredential
        } catch (error: GetCredentialCancellationException) { throw error }
        catch (error: NoCredentialException) { throw error }
        catch (error: GetCredentialException) { throw providerError("sign in with a passkey", publicKey, error) }
        if (reply == null) throw AccountError(401, "Choose a Mobster passkey.")
        Log.i("MobsterPasskey", "Credential retrieved; preparing server verification")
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
