package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.storage.FirebaseStorage
import com.google.firebase.storage.StorageMetadata
import kotlinx.coroutines.tasks.await
import java.io.ByteArrayOutputStream
import java.util.UUID

/**
 * Uploads profile pictures to an owner-scoped Storage object, then asks the
 * Mobster API to validate and attach the object path to the public profile.
 * Reads use the Storage SDK so Firebase Storage rules remain in force; no
 * long-lived download-token URL is exposed by this helper.
 */
object MobsterProfilePictureStorage {
    private const val MAX_BYTES = 5L * 1024L * 1024L

    suspend fun upload(context: Context, uri: Uri): String {
        val user = FirebaseAuth.getInstance().currentUser
            ?: throw IllegalStateException("Sign in to Mobster before changing your profile picture.")
        val contentType = when (context.contentResolver.getType(uri)?.lowercase()) {
            "image/jpeg", "image/jpg" -> "image/jpeg"
            "image/png" -> "image/png"
            "image/webp" -> "image/webp"
            else -> throw IllegalArgumentException("Choose a JPEG, PNG, or WebP image.")
        }
        val extension = when (contentType) {
            "image/jpeg" -> "jpg"
            "image/png" -> "png"
            else -> "webp"
        }
        val bytes = context.contentResolver.openInputStream(uri)?.use { input ->
            val output = ByteArrayOutputStream()
            val buffer = ByteArray(8 * 1024)
            var total = 0L
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                total += count
                require(total <= MAX_BYTES) { "Profile pictures must be 5 MB or smaller." }
                output.write(buffer, 0, count)
            }
            output.toByteArray()
        } ?: throw IllegalArgumentException("The selected image could not be opened.")
        require(bytes.isNotEmpty()) { "The selected image is empty." }

        val objectPath = "profilePictures/${user.uid}/${UUID.randomUUID().toString().replace("-", "")}.$extension"
        val reference = FirebaseStorage.getInstance().reference.child(objectPath)
        val previousPath = runCatching { MobsterApi.myProfile().optString("photoPath") }.getOrDefault("")

        try {
            val metadata = StorageMetadata.Builder().setContentType(contentType).build()
            reference.putBytes(bytes, metadata).await()
            MobsterApi.setProfilePicture(objectPath)
        } catch (error: Throwable) {
            runCatching { reference.delete().await() }
            throw error
        }

        if (previousPath.isNotBlank() && previousPath != objectPath) {
            runCatching { FirebaseStorage.getInstance().reference.child(previousPath).delete().await() }
        }
        return objectPath
    }

    suspend fun remove() {
        val previousPath = runCatching { MobsterApi.myProfile().optString("photoPath") }.getOrDefault("")
        MobsterApi.removeProfilePicture()
        if (previousPath.isNotBlank()) {
            runCatching { FirebaseStorage.getInstance().reference.child(previousPath).delete().await() }
        }
    }

    suspend fun loadBytes(objectPath: String): ByteArray =
        FirebaseStorage.getInstance().reference.child(objectPath).getBytes(MAX_BYTES).await()
}
