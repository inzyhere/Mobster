package com.inzyhere.universalvideoextractor

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * One opt-in, no-backup cache for the currently signed-in native account.
 * Called under MobsterNativeEngagement's lock; no network or shared storage.
 */
internal class MobsterEngagementStorage(context: Context) {
    private val file = AtomicFile(File(context.noBackupFilesDir, "mobster-engagement-v1"))
    private val alias = "mobster-engagement-v1"
    private val maxBytes = 512 * 1024
    private val maxEvents = 1000

    private fun keystore() = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

    private fun key(create: Boolean): SecretKey {
        (keystore().getKey(alias, null) as? SecretKey)?.let { return it }
        check(create) { "Cache key unavailable" }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder(alias,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        }.generateKey()
    }

    private fun aad(owner: String): ByteArray =
        ("mobster-engagement-v1|" + BuildConfig.MOBSTER_ACCOUNT_API_URL + "|" + owner)
            .toByteArray(Charsets.UTF_8)

    fun load(owner: String): List<JSONObject>? {
        if (!file.baseFile.exists() && !File(file.baseFile.path + ".bak").exists()) return null
        val encrypted = file.openRead().use { input ->
            val buffer = ByteArray(maxBytes + 1)
            var count = 0
            while (count < buffer.size) {
                val n = input.read(buffer, count, buffer.size - count)
                if (n < 0) break
                if (n == 0) break
                count += n
            }
            require(count in 29..maxBytes)
            buffer.copyOf(count)
        }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(false), GCMParameterSpec(128, encrypted.copyOfRange(0, 12)))
        cipher.updateAAD(aad(owner))
        val decoded = JSONObject(cipher.doFinal(encrypted, 12, encrypted.size - 12).toString(Charsets.UTF_8))
        require(decoded.getInt("version") == 1)
        val rows = decoded.getJSONArray("events")
        require(rows.length() <= maxEvents)
        return List(rows.length()) { rows.getJSONObject(it) }
    }

    fun save(owner: String, events: List<JSONObject>) {
        // Select the newest complete rows within the encrypted file budget.
        // The reserve covers the envelope, delimiters, IV and GCM tag.
        var remaining = maxBytes - 256
        val newest = ArrayList<JSONObject>()
        for (row in events.asReversed().take(maxEvents)) {
            val size = row.toString().toByteArray(Charsets.UTF_8).size + 1
            if (size > remaining) break
            remaining -= size
            newest.add(row)
        }
        val payload = JSONObject().put("version", 1).put("events", JSONArray(newest.asReversed()))
            .toString().toByteArray(Charsets.UTF_8)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key(true))
        cipher.updateAAD(aad(owner))
        require(cipher.iv.size == 12)
        val encrypted = cipher.iv + cipher.doFinal(payload)
        require(encrypted.size <= maxBytes)
        val stream = file.startWrite()
        try {
            stream.write(encrypted)
            file.finishWrite(stream)
        } catch (failure: Exception) {
            file.failWrite(stream)
            throw failure
        }
    }

    fun erase() {
        // Destroy the decryption key before removing ciphertext, so an
        // interrupted file deletion cannot expose a previous account's cache.
        val store = keystore()
        if (store.containsAlias(alias)) store.deleteEntry(alias)
        file.delete()
        check(!file.baseFile.exists() && !File(file.baseFile.path + ".bak").exists() &&
            !File(file.baseFile.path + ".new").exists()) { "Could not remove local cache" }
    }
}
