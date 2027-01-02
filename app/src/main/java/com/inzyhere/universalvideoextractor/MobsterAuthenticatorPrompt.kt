package com.inzyhere.universalvideoextractor

import android.app.Activity
import android.app.AlertDialog
import android.net.Uri
import android.widget.ScrollView
import android.widget.TextView
import android.graphics.Typeface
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
        val selected = withTimeoutOrNull(remaining) { authenticatorInput(activity, feedback, allowRecovery=true) }
            ?: throw AccountError(401,"Authenticator sign-in cancelled or expired.")
        if(selected is FactorInput.Recovery) {
            recoverMobsterAuthenticator(activity,proof)
            throw AccountError(401,"Authenticator reset. Sign in again with your new code.")
        }
        val code=(selected as FactorInput.Code).value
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

private sealed interface FactorInput {
    class Code(val value:String):FactorInput
    object Recovery:FactorInput
}

private suspend fun authenticatorInput(activity: Activity, feedback: String, allowRecovery: Boolean=false,
                                       recoveryCode: Boolean=false): FactorInput? =
    withContext(Dispatchers.Main.immediate) {
        suspendCancellableCoroutine { continuation ->
            if (activity.isFinishing || activity.isDestroyed) {
                continuation.resumeWith(Result.success(null))
                return@suspendCancellableCoroutine
            }
            val input=EditText(activity).apply {
                hint=if(recoveryCode) "Recovery code" else "000000"
                inputType=if(recoveryCode) InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
                    else InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
                filters=arrayOf(InputFilter.LengthFilter(if(recoveryCode) 32 else 6))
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
            fun finish(value:FactorInput?) {
                if(completed)return
                completed=true
                input.text?.clear()
                if(continuation.isActive)continuation.resumeWith(Result.success(value))
            }
            val builder=AlertDialog.Builder(activity)
                .setTitle(if(recoveryCode)"Use recovery code" else "Authenticator verification")
                .setMessage(feedback)
                .setView(container)
                .setNegativeButton("Cancel"){_,_->finish(null)}
                .setPositiveButton("Verify",null)
            if(allowRecovery)builder.setNeutralButton("Use recovery code"){_,_->finish(FactorInput.Recovery)}
            val dialog=builder.create()
            dialog.setOnDismissListener { finish(null) }
            continuation.invokeOnCancellation { activity.runOnUiThread { input.text?.clear();dialog.dismiss() } }
            if(!continuation.isActive)return@suspendCancellableCoroutine
            dialog.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
            dialog.show()
            dialog.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val value=input.text.toString().let { if(recoveryCode)it.lowercase(java.util.Locale.ROOT) else it }
                val valid=if(recoveryCode)value.matches(Regex("[0-9a-f]{32}")) else MobsterAuthenticatorChallenge.validCode(value)
                if(!valid)input.error=if(recoveryCode)"Enter the complete recovery code" else "Enter six digits"
                else {finish(FactorInput.Code(value));dialog.dismiss()}
            }
        }
    }

internal fun mobsterSetupKey(raw: String): String {
    val uri=Uri.parse(raw)
    require(uri.scheme=="otpauth" && uri.authority=="totp" && uri.fragment==null &&
        uri.getQueryParameter("issuer")=="Mobster" && uri.getQueryParameter("algorithm")=="SHA1" &&
        uri.getQueryParameter("digits")=="6" && uri.getQueryParameter("period")=="30")
    return uri.getQueryParameter("secret")?.takeIf { it.matches(Regex("[A-Z2-7]{32}")) }
        ?: throw IllegalArgumentException("Invalid authenticator setup")
}

internal suspend fun finishMobsterAuthenticatorSetup(
    activity: Activity, setup: JSONObject, submit:suspend (String,String)->JSONObject
): JSONObject {
    val challenge=setup.opt("enrollmentId") as? String ?: throw AccountError(503,"Authenticator setup unavailable.")
    val raw=setup.opt("setupUri") as? String ?: throw AccountError(503,"Authenticator setup unavailable.")
    val ttl=setup.opt("expiresInSeconds") as? Int ?: throw AccountError(503,"Authenticator setup unavailable.")
    if(!challenge.matches(Regex("[A-Za-z0-9_-]{32,128}")) || ttl !in 1..600)
        throw AccountError(503,"Authenticator setup unavailable.")
    val key=try { mobsterSetupKey(raw) } catch (_:Exception) { throw AccountError(503,"Invalid authenticator setup.") }
    val deadline=SystemClock.elapsedRealtime()+ttl*1000L
    var prefix=""
    repeat(5){
        val remaining=deadline-SystemClock.elapsedRealtime()
        if(remaining<=0)throw AccountError(401,"Authenticator setup expired. Start again.")
        val info=prefix+"In Google Authenticator, add an account using a time-based setup key. Enter this key manually for Mobster, then return and enter its six-digit code.\n\n"+key
        val selected=withTimeoutOrNull(remaining){authenticatorInput(activity,info)} as? FactorInput.Code
            ?:throw AccountError(401,"Authenticator setup cancelled or expired.")
        try { return submit(challenge,selected.value) }
        catch(error:AccountError){
            if(error.code !in setOf("invalid_factor","invalid_factor_recovery"))throw error
            prefix="That code was not accepted. Try again.\n\n"
        }
    }
    throw AccountError(401,"Authenticator setup ended. Start again.")
}

internal suspend fun showMobsterRecoveryCodes(activity:Activity,result:JSONObject) =
    withContext(Dispatchers.Main.immediate) {
        val array=result.optJSONArray("recoveryCodes")?:throw AccountError(503,"Recovery codes unavailable. Sign in again to replace them.")
        val codes=(0 until array.length()).map { array.optString(it) }
        require(codes.size==10 && codes.toSet().size==10 && codes.all { it.matches(Regex("[0-9a-f]{32}")) })
        suspendCancellableCoroutine<Unit> { continuation ->
            if(activity.isFinishing||activity.isDestroyed){
                continuation.resumeWith(Result.success(Unit));return@suspendCancellableCoroutine
            }
            val text=TextView(activity).apply {
                text=codes.joinToString("\n\n")
                typeface=Typeface.MONOSPACE
                isSaveEnabled=false
                val spacing=(24*activity.resources.displayMetrics.density).toInt()
                setPadding(spacing,spacing,spacing,spacing)
            }
            val scroll=ScrollView(activity).apply { addView(text) }
            val dialog=AlertDialog.Builder(activity).setTitle("Save your recovery codes")
                .setMessage("Keep these somewhere safe, separate from your phone. Each code works once. They won't be shown again.")
                .setView(scroll).setPositiveButton("Done",null).create()
            dialog.setOnDismissListener {
                text.text=""
                if(continuation.isActive)continuation.resumeWith(Result.success(Unit))
            }
            continuation.invokeOnCancellation { activity.runOnUiThread {text.text="";dialog.dismiss()} }
            if(!continuation.isActive)return@suspendCancellableCoroutine
            dialog.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
            dialog.show()
            dialog.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        }
    }

private suspend fun recoverMobsterAuthenticator(activity:Activity,proof:MobsterAuthenticatorChallenge) {
    val recovery=MobsterSession.call("POST","/auth/totp/recovery/options",JSONObject()
        .put("challenge",proof.challenge).put("bindingToken",proof.bindingToken))
    val challenge=recovery.opt("challenge") as? String ?: throw AccountError(503,"Recovery unavailable.")
    val binding=recovery.opt("bindingToken") as? String ?: throw AccountError(503,"Recovery unavailable.")
    if(recovery.opt("recoveryRequired")!=true|| !challenge.matches(Regex("[A-Za-z0-9_-]{32,128}"))||
        !binding.matches(Regex("[A-Za-z0-9_-]{32,128}")) || recovery.has("accessToken"))
        throw AccountError(503,"Recovery unavailable.")
    val ttl=recovery.opt("expiresInSeconds") as? Int ?: throw AccountError(503,"Recovery unavailable.")
    if(ttl !in 1..180)throw AccountError(503,"Recovery unavailable.")
    val selected=withTimeoutOrNull(ttl*1000L){authenticatorInput(activity,
        "Enter one unused recovery code. You will have to set up a new authenticator.",recoveryCode=true)} as? FactorInput.Code
        ?:throw AccountError(401,"Authenticator recovery cancelled or expired.")
    val reset=MobsterSession.call("POST","/auth/totp/recovery/verify",JSONObject()
        .put("challenge",challenge).put("bindingToken",binding).put("code",selected.value))
    val ticket=reset.opt("resetTicket") as? String ?: throw AccountError(503,"Recovery unavailable.")
    if(reset.opt("resetRequired")!=true || reset.has("accessToken") || !ticket.matches(Regex("[A-Za-z0-9_-]{32,128}")))
        throw AccountError(503,"Recovery unavailable.")
    val setup=MobsterSession.call("POST","/auth/totp/reset/options",JSONObject().put("resetTicket",ticket))
    val result=finishMobsterAuthenticatorSetup(activity,setup){id,code->
        MobsterSession.call("POST","/auth/totp/reset/confirm",JSONObject()
            .put("resetTicket",ticket).put("enrollmentId",id).put("code",code))
    }
    showMobsterRecoveryCodes(activity,result)
}
