package com.inzyhere.universalvideoextractor

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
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
        MobsterNativePush.initialize(context)
        file = AtomicFile(File(context.noBackupFilesDir, "mobster-account-v1"))
        MobsterNativeEngagement.initialize(context)
        if (!file.baseFile.exists()) {
            MobsterNativeEngagement.bind(null)
            MobsterNativePush.invalidate()
            return
        }
        try {
            val encrypted = file.readFully()
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, encrypted.copyOfRange(0, 12)))
            val saved = JSONObject(cipher.doFinal(encrypted, 12, encrypted.size - 12).toString(Charsets.UTF_8))
            if (BuildConfig.MOBSTER_ACCOUNT_API_URL.isNotBlank() &&
                saved.getString("origin") == BuildConfig.MOBSTER_ACCOUNT_API_URL) {
                val id = validate(saved)
                session = saved
                MobsterNativeEngagement.bind(id)
                owner.value = id
                MobsterNativePush.restore(id)
            } else forget()
        } catch (_: Exception) {
            forget()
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

    private fun validate(value: JSONObject): String {
        require(value.getString("accessToken").isNotBlank())
        require(value.getString("refreshToken").isNotBlank())
        val rawId = value.getString("accountId")
        val id = java.util.UUID.fromString(rawId).toString()
        require(rawId == id)
        Instant.parse(value.getString("expiresAt"))
        Instant.parse(value.getString("refreshExpiresAt"))
        return id
    }

    private fun save(value: JSONObject) {
        val id = validate(value)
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
        MobsterNativeEngagement.bind(id)
        owner.value = id
    }

    private fun forget() {
        MobsterNativePush.invalidate()
        file.delete()
        session = null
        MobsterNativeEngagement.bind(null)
        owner.value = null
    }

    suspend fun accept(value: JSONObject) = withContext(Dispatchers.IO) {
        lock.withLock {
            MobsterNativePush.invalidate()
            save(value)
            MobsterNativePush.schedule(followUp = true)
        }
    }

    suspend fun call(method: String, path: String, body: JSONObject? = null, token: String? = null,
                     idempotencyKey: String? = null, feedSession: String? = null,
                     chunk: ByteArray? = null, part: Int = 0): JSONObject =
        withContext(Dispatchers.IO) {
            val origin = BuildConfig.MOBSTER_ACCOUNT_API_URL
            if (origin.isBlank()) throw AccountError(503, "Account service is not connected in this build.")
            val http = URL(origin + "/v1" + path).openConnection() as HttpsURLConnection
            try {
                http.instanceFollowRedirects = false
                http.requestMethod = method
                http.connectTimeout = 15000
                http.readTimeout = when {
                    path == "/community/comment-media" || chunk != null || (path.startsWith("/me/storage/uploads/") && path.endsWith("/publish")) -> 180000
                    method == "POST" && path.startsWith("/uploads/") && path.endsWith("/finalize") -> 180000
                    path.startsWith("/me/storage/") || path == "/me/uploads/policy" -> 60000
                    else -> 20000
                }
                http.setRequestProperty("Accept", "application/json")
                if(method=="GET" && (path=="/feed" || path.startsWith("/feed?"))) {
                    java.util.Locale.getDefault().language.takeIf { it.matches(Regex("[a-z]{2,3}")) && it!="und" }
                        ?.let { http.setRequestProperty("Accept-Language",it) }
                }
                token?.let { http.setRequestProperty("Authorization", "Bearer " + it) }
                idempotencyKey?.let { http.setRequestProperty("Idempotency-Key", it) }
                feedSession?.let { http.setRequestProperty("X-Feed-Session", it) }
                if (chunk != null) {
                    require(body == null && part > 0 && method == "POST" && path.endsWith("/chunk"))
                    http.doOutput = true
                    http.setRequestProperty("X-Part-Number", part.toString())
                    http.setRequestProperty("Content-Type", "application/octet-stream")
                    http.setFixedLengthStreamingMode(chunk.size)
                    http.outputStream.use { it.write(chunk) }
                }
                body?.let {
                    http.doOutput = true
                    http.setRequestProperty("Content-Type", "application/json")
                    val json = it.toString()
                    // Android's JSONStringer may escape Base64 slashes. Keep this
                    // request within the server's bounded Base64 envelope.
                    val bytes = (if (path == "/community/comment-media") json.replace("\\/", "/")
                        else json).toByteArray(Charsets.UTF_8)
                    if (path == "/community/comment-media") http.setFixedLengthStreamingMode(bytes.size)
                    http.outputStream.use { stream -> stream.write(bytes) }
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
                if (path.startsWith("/search?") || path == "/search/history") {
                    val maxBytes = 2 * 1024 * 1024
                    require(http.contentLengthLong <= maxBytes)
                    val bytes = http.inputStream.use { stream ->
                        val output = java.io.ByteArrayOutputStream()
                        val buffer = ByteArray(8192)
                        while (true) {
                            val count = stream.read(buffer)
                            if (count < 0) break
                            require(output.size() + count <= maxBytes)
                            output.write(buffer,0,count)
                        }
                        output.toByteArray()
                    }
                    JSONObject(bytes.toString(Charsets.UTF_8))
                } else JSONObject(http.inputStream.bufferedReader().use { it.readText() })
            } finally { http.disconnect() }
        }

    suspend fun authenticated(method: String, path: String, body: JSONObject? = null,
                              expectedId: String? = accountId.value,
                              idempotencyKey: String? = null, feedSession: String? = null,
                              chunk: ByteArray? = null, part: Int = 0,
                              requestGuard: (() -> Boolean)? = null): JSONObject = withContext(Dispatchers.IO) {
        // Serialize refresh, but don't hold up unrelated requests during cloud transfers.
        val transfer = path.startsWith("/me/storage/") || path == "/me/uploads/policy" || path == "/community/comment-media"
        val token = lock.withLock {
            if (requestGuard != null && !requestGuard()) throw AccountError(409, "Stale request", "stale_push_request")
            val requestedOwner = expectedId ?: throw AccountError(401, "Sign in to your Mobster account.")
            var saved = session?.takeIf { it.getString("accountId") == requestedOwner }
                ?: throw AccountError(401, "Sign in to your Mobster account.")
            if (Instant.parse(saved.getString("expiresAt")).isBefore(Instant.now().plusSeconds(30))) {
                // Refresh tokens are single-use. Once rotation begins, persist
                // the replacement before honoring UI cancellation, otherwise
                // navigating away can leave a consumed token on disk.
                saved = rotateAndSave(saved, requestedOwner)
            }
            if (requestGuard != null && !requestGuard()) throw AccountError(409, "Stale request", "stale_push_request")
            if (transfer) return@withLock saved.getString("accessToken")
            try {
                return@withContext call(method, path, body, saved.getString("accessToken"), idempotencyKey, feedSession)
            } catch (failure: AccountError) {
                if (failure.status == 401 && failure.code == "unauthorized") forget()
                throw failure
            }
        }
        check(accountId.value == expectedId)
        try {
            call(method, path, body, token, idempotencyKey, feedSession, chunk, part)
        } catch (failure: AccountError) {
            if (failure.status == 401 && failure.code == "unauthorized") lock.withLock {
                if (session?.optString("accessToken") == token) forget()
            }
            throw failure
        }
    }

    /** Socket credentials stay in memory. Reuse the existing serialized, durable rotation. */
    suspend fun realtimeToken(expectedId: String, rejectedToken: String? = null): String =
        withContext(Dispatchers.IO) {
            lock.withLock {
                var saved = session?.takeIf { it.getString("accountId") == expectedId }
                    ?: throw AccountError(401, "Sign in to your Mobster account.")
                if (Instant.parse(saved.getString("expiresAt")).isBefore(Instant.now().plusSeconds(60)) ||
                    (rejectedToken != null && saved.getString("accessToken") == rejectedToken)) {
                    saved = rotateAndSave(saved, expectedId)
                }
                saved.getString("accessToken")
            }
        }

    private suspend fun rotateAndSave(previous: JSONObject, expectedId: String): JSONObject =
        withContext(NonCancellable) {
            val next = try {
                call("POST", "/auth/refresh", JSONObject().put("refreshToken", previous.getString("refreshToken")))
            } catch (failure: AccountError) {
                if (failure.status == 401) forget()
                throw failure
            }
            try {
                check(validate(next) == expectedId)
                save(next)
                next
            } catch (failure: Exception) {
                // The server may already have consumed the previous token.
                // Never retain it after a successful but unusable rotation.
                forget()
                throw failure
            }
        }

    suspend fun signOut() = withContext(Dispatchers.IO) {
        lock.withLock {
            MobsterNativePush.invalidate()
            try {
                session?.let { saved ->
                    var token = saved.getString("accessToken")
                    if (Instant.parse(saved.getString("expiresAt")).isBefore(Instant.now().plusSeconds(30))) {
                        token = rotateAndSave(saved, saved.getString("accountId")).getString("accessToken")
                    }
                    call("POST", "/auth/logout", JSONObject(), token)
                }
            } finally { forget() }
        }
    }

    suspend fun credentialsChanged() = withContext(Dispatchers.IO) { lock.withLock { forget() } }
}
