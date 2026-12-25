package com.inzyhere.universalvideoextractor

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.core.content.ContextCompat
import androidx.core.content.IntentCompat
import androidx.credentials.exceptions.CreateCredentialCancellationException
import com.google.android.gms.auth.api.phone.SmsRetriever
import com.google.android.gms.common.api.CommonStatusCodes
import com.google.android.gms.common.api.Status
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONObject
import java.util.Locale
import java.util.UUID

private val smsPattern = Regex("Mobster code: ([0-9]{6})\\r?\\nRef: ([a-f0-9]{12})\\r?\\n[A-Za-z0-9+/]{11}")

internal fun signupSmsCode(message: String, requestId: String): String? {
    val match = smsPattern.matchEntire(message.trim()) ?: return null
    return match.groupValues[1].takeIf { match.groupValues[2] == requestId.replace("-", "").take(12) }
}

/** Secrets stay only in the active composition, never saved in navigation or persisted. */
@Composable
internal fun MobsterSignupWizard(
    activity: MobsterAuthenticationActivity,
    client: MobsterAccountClient,
    configured: Boolean,
    onCreated: suspend (JSONObject) -> Unit,
) {
    val scope = rememberCoroutineScope()
    var phone by remember { mutableStateOf("+91") }
    var requestId by remember { mutableStateOf("") }
    var sent by remember { mutableStateOf(false) }
    var otp by remember { mutableStateOf("") }
    var autoCode by remember { mutableStateOf<String?>(null) }
    var ticket by remember { mutableStateOf("") }
    var username by remember { mutableStateOf("") }
    var usernameConfirmed by remember { mutableStateOf(false) }
    var passwordMode by remember { mutableStateOf(false) }
    var password by remember { mutableStateOf("") }
    var confirm by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    var cooldown by remember { mutableIntStateOf(0) }
    var avatar by remember { mutableStateOf<android.graphics.Bitmap?>(null) }

    val smsHandler = rememberUpdatedState<(String) -> Unit> { raw ->
        if (requestId.isNotEmpty() && ticket.isEmpty()) {
            signupSmsCode(raw, requestId)?.let { autoCode = it; otp = it }
        }
    }
    DisposableEffect(activity) {
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context?, intent: Intent?) {
                if (intent?.action != SmsRetriever.SMS_RETRIEVED_ACTION) return
                val status = IntentCompat.getParcelableExtra(intent, SmsRetriever.EXTRA_STATUS, Status::class.java)
                if (status?.statusCode == CommonStatusCodes.SUCCESS) {
                    intent.getStringExtra(SmsRetriever.EXTRA_SMS_MESSAGE)?.let(smsHandler.value)
                }
            }
        }
        val registered = runCatching {
            ContextCompat.registerReceiver(activity, receiver,
                IntentFilter(SmsRetriever.SMS_RETRIEVED_ACTION), SmsRetriever.SEND_PERMISSION,
                null, ContextCompat.RECEIVER_EXPORTED)
        }.isSuccess
        onDispose { if (registered) activity.unregisterReceiver(receiver) }
    }

    fun act(action: suspend () -> Unit) {
        if (busy || !configured) return
        busy = true; message = ""
        scope.launch {
            try { action() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: CreateCredentialCancellationException) { message = "Passkey creation cancelled. You can try again." }
            catch (error: AccountError) { message = error.message.orEmpty() }
            catch (_: Exception) { message = "Couldn't complete this step. Try again." }
            finally { busy = false }
        }
    }
    fun sendCode() = act {
        requestId = UUID.randomUUID().toString()
        otp = ""; autoCode = null; sent = false
        // Failure to use Google Play services does not prevent manually entering the SMS.
        withTimeoutOrNull(2000L) {
            try { SmsRetriever.getClient(activity).startSmsRetriever().await() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { }
        }
        client.requestPhoneCode(phone.trim(), requestId)
        sent = true; cooldown = 60
    }
    fun verify(code: String) = act {
        ticket = client.verifyPhoneCode(requestId, code)
        otp = ""; autoCode = null
    }

    LaunchedEffect(cooldown) {
        if (cooldown > 0) { delay(1000); cooldown-- }
    }
    LaunchedEffect(autoCode, busy, sent, ticket) {
        val code = autoCode
        if (code != null && !busy && sent && ticket.isEmpty()) {
            autoCode = null
            verify(code)
        }
    }

    when {
        ticket.isEmpty() -> {
            Text("1 of 3 · Verify your number", style = MaterialTheme.typography.titleLarge)
            Text("Confirm your mobile number once to create your account. Your number is private. You won't need to verify it for normal passkey sign-ins.")
            OutlinedTextField(phone, { phone = it.take(16) }, enabled = !busy && !sent,
                label = { Text("Mobile number with country code") }, singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone), modifier = Modifier.fillMaxWidth())
            Button(onClick = { sendCode() }, enabled = configured && !busy && cooldown == 0 &&
                phone.trim().matches(Regex("\\+[1-9][0-9]{7,14}")), modifier = Modifier.fillMaxWidth()) {
                Text(if (cooldown > 0) "Resend in ${cooldown}s" else if (sent) "Resend code" else "Send verification SMS")
            }
            if (sent) {
                Text("Enter the 6-digit code. Mobster can fill it automatically when supported.")
                OutlinedTextField(otp, { otp = it.filter(Char::isDigit).take(6) }, enabled = !busy,
                    label = { Text("Verification code") }, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                    modifier = Modifier.fillMaxWidth())
                Button(onClick = { verify(otp) }, enabled = !busy && otp.matches(Regex("[0-9]{6}")),
                    modifier = Modifier.fillMaxWidth()) { Text("Verify number") }
                TextButton(enabled = !busy, onClick = {
                    sent = false; requestId = ""; otp = ""; autoCode = null
                }) { Text("Change number") }
            }
        }
        !usernameConfirmed -> {
            Text("2 of 3 · Choose a username", style = MaterialTheme.typography.titleLarge)
            OutlinedTextField(username, { username = it.lowercase(Locale.ROOT).take(32) }, enabled = !busy,
                label = { Text("Username") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            Text("3–32 letters, digits or underscores. Your number is never shown.")
            Button(enabled = !busy && username.matches(Regex("[a-z0-9_]{3,32}")) && !username.startsWith("m_"),
                modifier = Modifier.fillMaxWidth(), onClick = { act {
                    val result = MobsterSession.call("POST", "/auth/usernames/availability",
                        JSONObject().put("username", username))
                    if (result.optBoolean("available")) usernameConfirmed = true
                    else message = "That username isn't available."
                } }) { Text("Continue") }
        }
        else -> {
            Text("3 of 3 · Finish your account", style = MaterialTheme.typography.titleLarge)
            Text("@$username", style = MaterialTheme.typography.titleMedium)
            MobsterSignupPhotoPicker(avatar, { avatar = it }, busy)
            Text("Profile photo is optional. If selected, we will upload it privately after account creation. It will not appear publicly until an approved photo can be attached.")
            if (passwordMode) {
                OutlinedTextField(password, { password = it }, label = { Text("Password") }, singleLine = true,
                    visualTransformation = PasswordVisualTransformation(), enabled = !busy,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password), modifier = Modifier.fillMaxWidth())
                OutlinedTextField(confirm, { confirm = it }, label = { Text("Confirm password") }, singleLine = true,
                    visualTransformation = PasswordVisualTransformation(), enabled = !busy,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password), modifier = Modifier.fillMaxWidth())
            }
            Button(enabled = !busy && (!passwordMode || (password == confirm && password.toByteArray().size in 12..1024)),
                modifier = Modifier.fillMaxWidth(), onClick = { act {
                    val session = if (passwordMode) client.passwordSignUp(username, password, ticket)
                    else client.signUp(username, ticket)
                    ticket = ""; password = ""; confirm = ""
                    avatar?.let { photo ->
                        val id = session.getString("accountId")
                        // Signup is already committed: a photo failure must never retry account creation.
                        val retained = retainSignupPhoto(activity, id, photo)
                        try {
                            val result = MobsterSession.call("POST", "/me/avatar/draft", signupPhotoPayload(photo),
                                session.getString("accessToken"))
                            if (result.optString("status") == "private_draft" && retained) discardSignupPhoto(activity, id)
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) {
                            // Device draft can be retried from the existing signed-in profile.
                        }
                    }
                    onCreated(session)
                } }) { Text(if (passwordMode) "Create account" else "Create passkey and account") }
            TextButton(enabled = !busy, onClick = { passwordMode = !passwordMode; password = ""; confirm = "" }) {
                Text(if (passwordMode) "Use a passkey instead" else "Use a password instead")
            }
            TextButton(enabled = !busy, onClick = { usernameConfirmed = false }) { Text("Change username") }
        }
    }
    if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
    if (message.isNotBlank()) Text(message, color = MaterialTheme.colorScheme.error)
    if (message.isNotBlank() && ticket.isNotEmpty() && !busy) {
        TextButton(onClick = {
            ticket = ""; usernameConfirmed = false; sent = false; otp = ""; autoCode = null; requestId = ""
        }) { Text("Verify number again") }
    }
}
