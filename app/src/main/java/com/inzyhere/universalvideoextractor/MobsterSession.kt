package com.inzyhere.universalvideoextractor

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.net.URL
import java.security.KeyStore
import java.time.Instant
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import javax.net.ssl.HttpsURLConnection

internal class AccountError(val status: Int, message: String, val code: String? = null) : Exception(message)

internal object MobsterSession {
    private const val keyAlias = "mobster-account-session-v1"
    private lateinit var file: AtomicFile
    private val lock = Mutex()
    private var session: JSONObject? = null
    private val owner = MutableStateFlow<String?>(null)
    val accountId = owner.asStateFlow()

    fun initialize(context: Context) {
        file = AtomicFile(File(context.noBackupFilesDir, "mobster-account-v1"))
        if (!file.baseFile.exists()) return
        try {
            val encrypted = file.readFully()
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, encrypted.copyOfRange(0, 12)))
            val saved = JSONObject(cipher.doFinal(encrypted, 12, encrypted.size - 12).toString(Charsets.UTF_8))
            if (saved.getString("origin") == BuildConfig.MOBSTER_ACCOUNT_API_URL) {
                session = saved
                owner.value = saved.getString("accountId")
            } else file.delete()
        } catch (_: Exception) {
            file.delete()
        }
    }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(keyAlias, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(KeyGenParameterSpec.Builder(keyAlias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        return generator.generateKey()
    }

    private fun save(value: JSONObject) {
        value.getString("accessToken")
        value.getString("refreshToken")
        val id = java.util.UUID.fromString(value.getString("accountId")).toString()
        Instant.parse(value.getString("expiresAt"))
        value.put("origin", BuildConfig.MOBSTER_ACCOUNT_API_URL)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, key()) }
        val bytes = cipher.iv + cipher.doFinal(value.toString().toByteArray(Charsets.UTF_8))
        val stream = file.startWrite()
        try {
            stream.write(bytes)
            file.finishWrite(stream)
        } catch (failure: Exception) {
            file.failWrite(stream)
            throw failure
        }
        session = value
        owner.value = id
    }

    private fun forget() {
        file.delete()
        session = null
        owner.value = null
    }

    suspend fun accept(value: JSONObject) = withContext(Dispatchers.IO) { lock.withLock { save(value) } }

    suspend fun call(method: String, path: String, body: JSONObject? = null, token: String? = null): JSONObject =
        withContext(Dispatchers.IO) {
            val origin = BuildConfig.MOBSTER_ACCOUNT_API_URL
            if (origin.isBlank()) throw AccountError(503, "Account service is unavailable.")
            val http = URL(origin + "/v1" + path).openConnection() as HttpsURLConnection
            try {
                http.instanceFollowRedirects = false
                http.requestMethod = method
                http.connectTimeout = 15000
                http.readTimeout = 20000
                http.setRequestProperty("Accept", "application/json")
                token?.let { http.setRequestProperty("Authorization", "Bearer " + it) }
                body?.let {
                    http.doOutput = true
                    http.setRequestProperty("Content-Type", "application/json")
                    http.outputStream.use { stream -> stream.write(it.toString().toByteArray(Charsets.UTF_8)) }
                }
                val status = http.responseCode
                if (status !in 200..299) {
                    val error = http.errorStream?.bufferedReader()?.use { it.readText() }.orEmpty()
                    val code = runCatching { JSONObject(error).optString("code") }.getOrNull()
                    val message = when {
                        code == "username_unavailable" -> "That username is taken."
                        code == "credential_conflict" -> "Keep at least one sign-in method on your account."
                        status == 401 -> "Please confirm your sign-in details and try again."
                        status == 429 -> "Please wait a moment before trying again."
                        status == 400 -> "Check your details and try again."
                        else -> "Mobster accounts are unavailable. Please try again later."
                    }
                    throw AccountError(status, message, code)
                }
                JSONObject(http.inputStream.bufferedReader().use { it.readText() })
            } finally { http.disconnect() }
        }

    suspend fun authenticated(method: String, path: String, body: JSONObject? = null,
                              expectedId: String? = accountId.value): JSONObject = withContext(Dispatchers.IO) {
        lock.withLock {
            var saved = session?.takeIf { expectedId != null && it.getString("accountId") == expectedId }
                ?: throw AccountError(401, "Sign in to your Mobster account.")
            if (Instant.parse(saved.getString("expiresAt")).isBefore(Instant.now().plusSeconds(30))) {
                val next = try {
                    call("POST", "/auth/refresh", JSONObject().put("refreshToken", saved.getString("refreshToken")))
                } catch (failure: AccountError) {
                    if (failure.status == 401) forget()
                    throw failure
                }
                check(next.getString("accountId") == expectedId)
                save(next)
                saved = next
            }
            try {
                call(method, path, body, saved.getString("accessToken"))
            } catch (failure: AccountError) {
                if (failure.status == 401 && failure.code == "unauthorized") forget()
                throw failure
            }
        }
    }

    suspend fun signOut() = withContext(Dispatchers.IO) {
        lock.withLock {
            try {
                session?.let { saved ->
                    var token = saved.getString("accessToken")
                    if (Instant.parse(saved.getString("expiresAt")).isBefore(Instant.now().plusSeconds(30))) {
                        token = call("POST", "/auth/refresh", JSONObject().put("refreshToken", saved.getString("refreshToken"))).getString("accessToken")
                    }
                    call("POST", "/auth/logout", JSONObject(), token)
                }
            } finally { forget() }
        }
    }

    suspend fun credentialsChanged() = withContext(Dispatchers.IO) { lock.withLock { forget() } }
}
