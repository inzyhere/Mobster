package com.inzyhere.universalvideoextractor

import android.content.Context
import android.graphics.Bitmap
import android.util.Base64
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.security.MessageDigest
import java.util.UUID

/** Explicitly published profile photos use the existing verified private asset route.
 *  The earlier private draft is never automatically made public or removed. */
internal object MobsterAvatarPublication {
    class AttachPending : IllegalStateException("Photo uploaded, but profile selection was not confirmed.")

    internal fun publishedAvatarAsset(result: JSONObject): String {
        check(result.optString("state") == "verified" &&
            result.optString("publicationState") == "published" &&
            result.optString("visibility") == "private" &&
            result.optString("rightsState") == "cleared" &&
            result.optString("moderationState") == "approved" &&
            result.optString("safetyState") in setOf("clean", "unscanned") &&
            result.optString("availabilityState") == "available" &&
            result.optString("mediaType") == "image" &&
            result.optString("mimeType") == "image/jpeg") { "Profile photo publication was not confirmed." }
        return UUID.fromString(result.getString("contentId")).toString()
    }

    suspend fun publish(context: Context, owner: String, photo: Bitmap, shouldContinue: () -> Boolean): String {
        check(shouldContinue())
        val bytes = Base64.decode(signupPhotoPayload(photo).getString("jpeg"), Base64.NO_WRAP)
        val hash = MessageDigest.getInstance("SHA-256").digest(bytes)
            .joinToString("") { "%02x".format(it.toInt() and 255) }
        val prefs = context.applicationContext.getSharedPreferences("mobster_avatar_publication_" +
            UUID.fromString(owner).toString(), Context.MODE_PRIVATE)
        suspend fun requestId(fresh: Boolean = false): String = withContext(Dispatchers.IO) {
            check(shouldContinue())
            if (!fresh && prefs.getString("pendingHash", null) == hash) {
                prefs.getString("pendingId", null)?.let { return@withContext UUID.fromString(it).toString() }
            }
            val id = UUID.randomUUID().toString()
            check(prefs.edit().putString("pendingHash", hash).putString("pendingId", id).commit())
            id
        }
        var id = requestId()
        val uploaded = try {
            MobsterNativeUpload.uploadAvatar(context, owner, bytes, id, shouldContinue)
        } catch (failure: AccountError) {
            // A 410 confirms the transfer expired. Do not create a replacement
            // for an uncertain response; retry the same idempotent operation.
            if (failure.status != 410) throw failure
            id = requestId(fresh = true)
            MobsterNativeUpload.uploadAvatar(context, owner, bytes, id, shouldContinue)
        }
        val asset = publishedAvatarAsset(uploaded)
        check(shouldContinue())
        try {
            val selected = MobsterSession.authenticated("POST", "/me/avatar",
                JSONObject().put("assetId", asset), expectedId = owner, requestGuard = shouldContinue)
            check(selected.optString("avatarAssetId") == asset && shouldContinue())
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { throw AttachPending() }
        withContext(Dispatchers.IO) {
            if (prefs.getString("pendingId", null) == id)
                prefs.edit().remove("pendingHash").remove("pendingId").apply()
        }
        return asset
    }
}
