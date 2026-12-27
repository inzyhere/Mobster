package com.inzyhere.universalvideoextractor

import android.app.Activity
import android.content.pm.PackageManager
import android.util.Log
import androidx.credentials.exceptions.CreateCredentialException
import androidx.credentials.exceptions.CreateCredentialCancellationException
import androidx.credentials.exceptions.GetCredentialException
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.NoCredentialException
import androidx.credentials.exceptions.publickeycredential.CreatePublicKeyCredentialDomException
import androidx.credentials.exceptions.publickeycredential.GetPublicKeyCredentialDomException
import kotlinx.coroutines.CancellationException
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

    // Check the configured RP before credential creation. Never send
    // credentials, tokens or challenge data to the relying-party host.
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
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { null }
    }

    private fun requireConfiguredRp(publicKey: JSONObject) {
        val rp = publicKey.optJSONObject("rp")?.optString("id") ?: publicKey.optString("rpId")
        val configured = BuildConfig.MOBSTER_PASSKEY_RP_ID
        if (configured.isBlank() || !rp.equals(configured, ignoreCase = true)) {
            throw AccountError(400, "Passkey domain mismatch. This app build must use the account server's configured relying-party domain.")
        }
        val statements = runCatching { JSONArray(activity.getString(R.string.mobster_asset_statements)) }.getOrNull()
        val include = "https://$configured/.well-known/assetlinks.json"
        if (statements == null || (0 until statements.length()).none {
                statements.optJSONObject(it)?.optString("include") == include
            }) {
            throw AccountError(400, "This app build is missing its passkey domain association.")
        }
    }

    private suspend fun providerError(operation: String, publicKey: JSONObject, error: Exception): AccountError {
        // Class names only: never log provider messages, responses or credentials.
        val code = when (error) {
            is CreatePublicKeyCredentialDomException -> error.domError.javaClass.simpleName
            is GetPublicKeyCredentialDomException -> error.domError.javaClass.simpleName
            else -> error.javaClass.simpleName
        }
        Log.w("MobsterPasskey", "$operation: $code")
        val association = associationProblem(publicKey)
        val detail = when (code) {
            "DataError" -> "The credential provider rejected the registration data. Check for a password manager update or choose another passkey provider."
            "SecurityError" -> "The credential provider rejected this app's passkey domain or signing identity."
            "InvalidStateError" -> "A matching passkey may already exist in your credential provider. Try signing in with it or choose a different provider."
            "NotAllowedError", "AbortError" -> "The credential provider cancelled or did not allow the request. Try again with the device unlocked."
            "CreateCredentialNoCreateOptionException", "CreateCredentialProviderConfigurationException",
            "CreateCredentialUnsupportedException" -> "No compatible passkey provider is available. Enable a passkey-capable password manager in Android settings."
            else -> "Could not $operation on this device. Try again or choose another credential provider."
        }
        return AccountError(400, "${association ?: detail} ($code)")
    }

    private fun omitOptionalNulls(value: JSONObject) {
        for (name in value.keys().asSequence().toList()) {
            if (value.isNull(name)) value.remove(name)
            else {
                value.optJSONObject(name)?.let(::omitOptionalNulls)
                value.optJSONArray(name)?.let { array ->
                    for (i in 0 until array.length()) array.optJSONObject(i)?.let(::omitOptionalNulls)
                }
            }
        }
    }

    private fun androidRegistrationOptions(publicKey: JSONObject): JSONObject {
        val request = JSONObject(publicKey.toString())
        fun validateId(value: String, minimum: Int, maximum: Int, name: String) {
            val size = if (value.matches(Regex("[A-Za-z0-9_-]+"))) runCatching {
                android.util.Base64.decode(value, android.util.Base64.URL_SAFE or android.util.Base64.NO_WRAP or android.util.Base64.NO_PADDING).size
            }.getOrDefault(0) else 0
            if (size !in minimum..maximum) throw AccountError(400, "Invalid passkey registration $name.")
        }
        validateId(request.optString("challenge"), 16, 1024, "challenge")
        val user = request.optJSONObject("user") ?: throw AccountError(400, "Missing passkey account data.")
        validateId(user.optString("id"), 1, 64, "user identifier")
        if (user.optString("name").isBlank() || user.optString("displayName").isBlank())
            throw AccountError(400, "Missing passkey account name.")
        // Optional JSON nulls are not valid WebAuthn dictionary members on
        // some Android providers. Keep the actual challenge, RP and identity.
        omitOptionalNulls(request)
        if (!request.has("attestation")) request.put("attestation", "none")
        val offered = request.optJSONArray("pubKeyCredParams") ?: JSONArray()
        val compatible = JSONArray()
        // Keep only server-offered Android-compatible algorithms, ES256 then RS256.
        for (algorithm in listOf(-7, -257)) {
            for (index in 0 until offered.length()) {
                val option = offered.optJSONObject(index) ?: continue
                if (option.optString("type") == "public-key" && option.optInt("alg") == algorithm) {
                    compatible.put(option)
                    break
                }
            }
        }
        if (!(0 until compatible.length()).any { compatible.optJSONObject(it)?.optInt("alg") == -7 })
            throw AccountError(400, "The account server did not offer the required ES256 passkey algorithm.")
        request.put("pubKeyCredParams", compatible)
        val selection = request.optJSONObject("authenticatorSelection")
        if (selection?.optString("residentKey") == "required") selection.put("requireResidentKey", true)
        return request
    }

    private suspend fun register(options: JSONObject): JSONObject {
        val publicKey = options.getJSONObject("publicKey")
        requireConfiguredRp(publicKey)
        associationProblem(publicKey)?.let { throw AccountError(400, it) }
        val normalized = androidRegistrationOptions(publicKey)
        // Log only option structure, never challenge/user IDs or credential data.
        Log.i("MobsterPasskey", "Registration option keys: " + normalized.keys().asSequence().toList().sorted().joinToString(","))
        val request = CreatePublicKeyCredentialRequest(normalized.toString())
        val created = try {
            credentials.createCredential(activity, request) as? CreatePublicKeyCredentialResponse
        } catch (error: CreateCredentialCancellationException) { throw error }
        catch (error: CreateCredentialException) { throw providerError("create a passkey", publicKey, error) }
        if (created == null) throw AccountError(400, "Your device did not return a newly created passkey.")
        Log.i("MobsterPasskey", "Credential created; preparing server verification")
        return JSONObject().put("challengeId", options.getString("challengeId"))
            .put("credential", JSONObject(created.registrationResponseJson))
    }

    suspend fun requestSignupEmailCode(email: String, requestId: String) {
        val response = try {
            MobsterSession.call("POST", "/auth/signup/email/send",
                JSONObject().put("email", email).put("requestId", requestId))
        } catch (error: org.json.JSONException) {
            // A malformed success response can arrive after delivery; do not
            // automatically send a second OTP or discard the request identity.
            throw java.io.IOException("Unconfirmed signup email response", error)
        }
        if (!response.optBoolean("accepted")) {
            throw java.io.IOException("Unconfirmed signup email response")
        }
    }

    suspend fun verifySignupEmailCode(requestId: String, code: String): String =
        MobsterSession.call("POST", "/auth/signup/email/verify",
            JSONObject().put("requestId", requestId).put("code", code)).getString("signupTicket")

    suspend fun signUp(username: String, signupTicket: String): JSONObject {
        val options = MobsterSession.call("POST", "/auth/accounts", JSONObject()
            .put("credentialMethod", "passkey").put("username", username).put("signupTicket", signupTicket))
        return MobsterSession.call("POST", "/auth/passkeys/signup/verify",
            register(options).put("signupTicket", signupTicket))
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
        requireConfiguredRp(publicKey)
        associationProblem(publicKey)?.let { throw AccountError(400, it) }
        val normalized = JSONObject(publicKey.toString())
        omitOptionalNulls(normalized)
        if (normalized.optJSONArray("allowCredentials")?.length() == 0) normalized.remove("allowCredentials")
        val option = GetPublicKeyCredentialOption(normalized.toString())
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

    suspend fun passwordSignUp(username: String, password: String, signupTicket: String): JSONObject =
        MobsterSession.call("POST", "/auth/accounts", JSONObject()
            .put("credentialMethod", "password").put("username", username.trim().lowercase(java.util.Locale.ROOT))
            .put("password", password).put("signupTicket", signupTicket))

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
