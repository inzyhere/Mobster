package com.inzyhere.universalvideoextractor

import android.app.Activity
import android.app.AlertDialog
import android.os.SystemClock
import android.text.InputFilter
import android.text.InputType
import android.view.WindowManager
import android.widget.EditText
import android.widget.FrameLayout
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONObject

/** Ephemeral credential continuation; not a session and not saveable state. */
internal class MobsterAuthenticatorChallenge private constructor(
    val challenge: String,
    val bindingToken: String,
    val expiresInSeconds: Int
) {
    companion object {
        fun from(response: JSONObject): MobsterAuthenticatorChallenge? {
            if (!response.has("mfaRequired")) return null
            require(response.opt("mfaRequired") == true)
            require(!response.has("accessToken") && !response.has("refreshToken") && !response.has("accountId"))
            val challenge = response.opt("challenge") as? String ?: throw IllegalArgumentException()
            val binding = response.opt("bindingToken") as? String ?: throw IllegalArgumentException()
            val ttl = response.opt("expiresInSeconds") as? Int ?: throw IllegalArgumentException()
            require(challenge.matches(Regex("[A-Za-z0-9_-]{32,128}")) &&
                binding.matches(Regex("[A-Za-z0-9_-]{32,128}")) && ttl in 1..180)
            return MobsterAuthenticatorChallenge(challenge, binding, ttl)
        }
        fun validCode(code: String): Boolean = code.matches(Regex("[0-9]{6}"))
    }
}

/** Native prompt reused by every primary and step-up credential flow.
 * Challenge/code live only in coroutine/UI memory; never in saved state.
 * A fresh primary proof is required after cancellation, expiry or uncertain I/O.
 */
internal suspend fun finishMobsterAuthenticator(
    activity: Activity, result: JSONObject
): JSONObject {
    val proof = try { MobsterAuthenticatorChallenge.from(result) }
    catch (_: Exception) { throw AccountError(503,"Authenticator response was invalid. Sign in again.") }
        ?: return result
    val deadline = SystemClock.elapsedRealtime() + proof.expiresInSeconds * 1000L
    var feedback = "Enter the six-digit code from your authenticator app."
    repeat(5) {
        val remaining = deadline - SystemClock.elapsedRealtime()
        if (remaining <= 0L) throw AccountError(401,"Authenticator verification expired. Sign in again.")
        val code = withTimeoutOrNull(remaining) { authenticatorCode(activity, feedback) }
            ?: throw AccountError(401,"Authenticator sign-in cancelled or expired.")
        try {
            val response = MobsterSession.call("POST","/auth/totp/verify",JSONObject()
                .put("challenge",proof.challenge).put("bindingToken",proof.bindingToken).put("code",code))
            if (response.has("mfaRequired") || !response.has("accessToken") || !response.has("refreshToken"))
                throw AccountError(503,"Authenticator response was invalid. Sign in again.")
            return response
        } catch (error: AccountError) {
            if (error.code != "invalid_factor") throw error
            feedback = "That code wasn't accepted. Check your authenticator and try again."
        }
    }
    throw AccountError(401,"Authenticator verification ended. Sign in again.")
}

private suspend fun authenticatorCode(activity:Activity, feedback:String):String? =
    withContext(Dispatchers.Main.immediate) {
        suspendCancellableCoroutine { continuation ->
            if (activity.isFinishing || activity.isDestroyed) {
                continuation.resumeWith(Result.success(null))
                return@suspendCancellableCoroutine
            }
            val input=EditText(activity).apply {
                hint="000000"
                inputType=InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
                filters=arrayOf(InputFilter.LengthFilter(6))
                isSingleLine=true
                isSaveEnabled=false
                importantForAutofill=android.view.View.IMPORTANT_FOR_AUTOFILL_NO
                setSelectAllOnFocus(false)
            }
            val container=FrameLayout(activity)
            val spacing=(24*activity.resources.displayMetrics.density).toInt()
            container.setPadding(spacing,0,spacing,0)
            container.addView(input,FrameLayout.LayoutParams(-1,-2))
            var completed=false
            fun finish(value:String?) {
                if(completed)return
                completed=true
                input.text?.clear()
                if(continuation.isActive)continuation.resumeWith(Result.success(value))
            }
            val dialog=AlertDialog.Builder(activity)
                .setTitle("Authenticator verification")
                .setMessage(feedback)
                .setView(container)
                .setNegativeButton("Cancel"){_,_->finish(null)}
                .setPositiveButton("Verify",null)
                .create()
            dialog.setOnDismissListener { finish(null) }
            continuation.invokeOnCancellation { activity.runOnUiThread { input.text?.clear();dialog.dismiss() } }
            if(!continuation.isActive)return@suspendCancellableCoroutine
            dialog.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
            dialog.show()
            dialog.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val value=input.text.toString()
                if(!MobsterAuthenticatorChallenge.validCode(value))input.error="Enter six digits"
                else { finish(value);dialog.dismiss() }
            }
        }
    }
