package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.ui.Alignment
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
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
    var requestId by remember { mutableStateOf("") }
    var sent by remember { mutableStateOf(false) }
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
    var privateAccountsAvailable by remember { mutableStateOf(false) }
    var privateAccount by remember { mutableStateOf(false) }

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
        otp = ""; sent = false
        client.requestSignupEmailCode(email.trim(), requestId)
        sent = true; cooldown = 60
    }
    fun verify(code: String) = act {
        ticket = client.verifySignupEmailCode(requestId, code)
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
                Text(if (cooldown > 0) "Resend in ${cooldown}s" else if (sent) "Resend code" else "Send verification email")
            }
            if (sent) {
                Text("Enter the 6-digit code from your email.")
                OutlinedTextField(otp, { otp = it.filter(Char::isDigit).take(6) }, enabled = !busy,
                    label = { Text("Verification code") }, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                    modifier = Modifier.fillMaxWidth())
                Button(onClick = { verify(otp) }, enabled = !busy && otp.matches(Regex("[0-9]{6}")),
                    modifier = Modifier.fillMaxWidth()) { Text("Verify email") }
                TextButton(enabled = !busy, onClick = {
                    sent = false; requestId = ""; otp = ""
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
                    if (result.optBoolean("available")) {
                        privateAccountsAvailable = result.optBoolean("privateAccounts")
                        if (!privateAccountsAvailable) privateAccount = false
                        usernameConfirmed = true
                    } else message = "That username isn't available."
                } }) { Text("Continue") }
        }
        else -> {
            Text("3 of 3 · Finish your account", style = MaterialTheme.typography.titleLarge)
            Text("@$username", style = MaterialTheme.typography.titleMedium)
            MobsterSignupPhotoPicker(avatar, { avatar = it }, busy)
            Text("Profile photo is optional. If selected, we will upload it privately after account creation. It will not appear publicly until an approved photo can be attached.")
            if (privateAccountsAvailable) {
                Text("Account privacy", style = MaterialTheme.typography.titleMedium)
                Column(Modifier.selectableGroup()) {
                    listOf(
                        Triple(false, "Public account", "Anyone can discover your public posts and follow you."),
                        Triple(true, "Private account", "Only approved followers can see your posts and stories.")
                    ).forEach { (mode, title, description) ->
                        Row(Modifier.fillMaxWidth().selectable(selected = privateAccount == mode,
                            enabled = !busy, role = Role.RadioButton, onClick = { privateAccount = mode })
                            .padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                            RadioButton(selected = privateAccount == mode, onClick = null, enabled = !busy)
                            Column(Modifier.padding(start = 12.dp).weight(1f)) {
                                Text(title, style = MaterialTheme.typography.bodyLarge)
                                Text(description, style = MaterialTheme.typography.bodySmall)
                            }
                        }
                    }
                }
                Text("You can change this in Account privacy later.",
                    style = MaterialTheme.typography.bodySmall)
            }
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
                    val session = if (passwordMode) client.passwordSignUp(username, password, ticket, privateAccount)
                    else client.signUp(username, ticket, privateAccount)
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
            ticket = ""; usernameConfirmed = false; sent = false; otp = ""; requestId = ""
        }) { Text("Verify email again") }
    }
}
