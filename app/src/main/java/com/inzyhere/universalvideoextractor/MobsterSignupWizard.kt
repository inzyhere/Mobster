package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.credentials.exceptions.CreateCredentialCancellationException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.util.Locale
import java.util.UUID

// Retained only for the legacy SMS parser regression contract; email signup no longer reads SMS.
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
    var email by remember { mutableStateOf("") }
    var delivery by remember { mutableStateOf(SignupEmailDelivery()) }
    val sent = delivery.hasChallenge
    var otp by remember { mutableStateOf("") }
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
    var avatarAttested by remember { mutableStateOf(false) }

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
        val candidate = UUID.randomUUID().toString()
        try {
            delivery = delivery.attempt(candidate) { request ->
                client.requestSignupEmailCode(email.trim(), request)
            }
            otp = ""
            cooldown = SignupEmailDelivery.RESEND_SECONDS
            if (!delivery.confirmed) {
                message = "Delivery could not be confirmed. Check your email, or resend when available."
            }
        } catch (error: AccountError) {
            // A rejected resend must not discard the previously usable code.
            if (error.status == 429) cooldown = SignupEmailDelivery.RESEND_SECONDS
            throw error
        }
    }
    fun verify(code: String) = act {
        ticket = client.verifySignupEmailCode(delivery.requestId, code)
        otp = ""
    }

    LaunchedEffect(cooldown) {
        if (cooldown > 0) { delay(1000); cooldown-- }
    }
    when {
        ticket.isEmpty() -> {
            Text("1 of 3 · Verify your email", style = MaterialTheme.typography.titleLarge)
            Text("Confirm your email once to create your account. It is not displayed on your profile, and you won't need to verify it for normal passkey sign-ins.")
            OutlinedTextField(email, { email = it.take(254) }, enabled = !busy && !sent,
                label = { Text("Email address") }, singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email), modifier = Modifier.fillMaxWidth())
            Button(onClick = { sendCode() }, enabled = configured && !busy && cooldown == 0 &&
                android.util.Patterns.EMAIL_ADDRESS.matcher(email.trim()).matches(), modifier = Modifier.fillMaxWidth()) {
                Text(when {
                    busy -> "Please wait…"
                    cooldown > 0 -> "Resend in ${cooldown}s"
                    sent -> "Resend code"
                    else -> "Send verification email"
                })
            }
            if (sent) {
                Text(if (delivery.confirmed) "Enter the 6-digit code from your email."
                    else "If an email arrived, enter its 6-digit code.")
                OutlinedTextField(otp, { otp = it.filter(Char::isDigit).take(6) }, enabled = !busy,
                    label = { Text("Verification code") }, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                    modifier = Modifier.fillMaxWidth())
                Button(onClick = { verify(otp) }, enabled = !busy && otp.matches(Regex("[0-9]{6}")),
                    modifier = Modifier.fillMaxWidth()) { Text("Verify email") }
                TextButton(enabled = !busy, onClick = {
                    delivery = SignupEmailDelivery(); otp = ""; message = ""
                }) { Text("Change email") }
            }
        }
        !usernameConfirmed -> {
            Text("2 of 3 · Choose a username", style = MaterialTheme.typography.titleLarge)
            OutlinedTextField(username, { username = it.lowercase(Locale.ROOT).take(32) }, enabled = !busy,
                label = { Text("Username") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            Text("3–32 letters, digits or underscores. Your email is never shown.")
            Button(enabled = !busy && username.matches(Regex("[a-z0-9_]{3,32}")) && !username.startsWith("m_"),
                modifier = Modifier.fillMaxWidth(), onClick = { act {
                    val result = MobsterSession.call("POST", "/auth/usernames/availability",
                        JSONObject().put("username", username).put("signupTicket", ticket))
                    if (result.optBoolean("available")) usernameConfirmed = true
                    else message = "That username isn't available."
                } }) { Text("Continue") }
        }
        else -> {
            Text("3 of 3 · Finish your account", style = MaterialTheme.typography.titleLarge)
            Text("@$username", style = MaterialTheme.typography.titleMedium)
            MobsterSignupPhotoPicker(avatar, { avatar = it; avatarAttested = false }, busy)
            if (avatar != null) Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                Checkbox(checked = avatarAttested, onCheckedChange = { avatarAttested = it }, enabled = !busy)
                Text("I own this image or have permission to use it as my public profile photo.")
            }
            if (passwordMode) {
                OutlinedTextField(password, { password = it }, label = { Text("Password") }, singleLine = true,
                    visualTransformation = PasswordVisualTransformation(), enabled = !busy,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password), modifier = Modifier.fillMaxWidth())
                OutlinedTextField(confirm, { confirm = it }, label = { Text("Confirm password") }, singleLine = true,
                    visualTransformation = PasswordVisualTransformation(), enabled = !busy,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password), modifier = Modifier.fillMaxWidth())
            }
            Button(enabled = !busy && (avatar == null || avatarAttested) &&
                (!passwordMode || (password == confirm && password.toByteArray().size in 12..1024)),
                modifier = Modifier.fillMaxWidth(), onClick = { act {
                    val photo = avatar?.takeIf { avatarAttested }
                    val session = if (passwordMode) client.passwordSignUp(username, password, ticket)
                    else client.signUp(username, ticket)
                    ticket = ""; password = ""; confirm = ""
                    // Persist the committed account before uploading its optional
                    // photo. The activity can close as the owner changes; do not
                    // retry account creation or implicitly publish an unchosen image.
                    withContext(NonCancellable) {
                        val id = session.getString("accountId")
                        val context = activity.applicationContext
                        val retained = photo?.let { retainSignupPhoto(context, id, it) } == true
                        onCreated(session)
                        if (photo != null && MobsterSession.accountId.value == id) {
                            val generation = MobsterSession.sessionGeneration.value
                            val current = { MobsterSession.accountId.value == id &&
                                MobsterSession.sessionGeneration.value == generation }
                            try {
                                MobsterAvatarPublication.publish(context, id, photo, current)
                                if (retained && current()) discardSignupPhoto(context, id)
                            } catch (_: Exception) {
                                // Signup succeeded. A retained photo can be retried
                                // from Edit profile without creating another account.
                            }
                        }
                    }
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
            ticket = ""; usernameConfirmed = false; delivery = SignupEmailDelivery(); otp = ""
        }) { Text("Verify email again") }
    }
}
