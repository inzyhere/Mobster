package com.inzyhere.universalvideoextractor

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.credentials.exceptions.CreateCredentialCancellationException
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.NoCredentialException
import com.google.firebase.auth.FirebaseAuth
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await
import org.json.JSONObject

class MobsterAuthenticationActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { MobsterAppTheme { AccountScreen(this) } }
    }
}

@Composable
private fun AccountScreen(activity: MobsterAuthenticationActivity) {
    val client = remember(activity) { MobsterAccountClient(activity) }
    val owner by MobsterSession.accountId.collectAsState()
    val scope = rememberCoroutineScope()
    val legacy = remember(owner) { FirebaseAuth.getInstance().currentUser?.takeUnless { it.isAnonymous } }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    var passwordLogin by remember(owner) { mutableStateOf(false) }
    var username by remember(owner) { mutableStateOf("") }
    var password by remember(owner) { mutableStateOf("") }
    var newPassword by remember(owner) { mutableStateOf("") }
    var proofPassword by remember(owner) { mutableStateOf("") }
    var usePasswordProof by remember(owner) { mutableStateOf(false) }
    var showPasswordEditor by remember(owner) { mutableStateOf(false) }
    var profile by remember(owner) { mutableStateOf<JSONObject?>(null) }
    var methods by remember(owner) { mutableStateOf<JSONObject?>(null) }
    var profileError by remember(owner) { mutableStateOf(false) }
    var methodsError by remember(owner) { mutableStateOf(false) }
    var editingProfile by remember(owner) { mutableStateOf(false) }
    var displayNameDraft by remember(owner) { mutableStateOf("") }
    var bioDraft by remember(owner) { mutableStateOf("") }
    var changes by remember { mutableIntStateOf(0) }
    var suggestions by remember(username) { mutableStateOf(emptyList<String>()) }

    LaunchedEffect(owner, changes) {
        val id = owner ?: return@LaunchedEffect
        profileError = false
        methodsError = false
        try {
            val result = MobsterSession.authenticated("GET", "/me/profile", expectedId = id)
            if (MobsterSession.accountId.value == id) profile = result
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { if (MobsterSession.accountId.value == id) profileError = true }
        if (MobsterSession.accountId.value != id) return@LaunchedEffect
        try {
            val result = MobsterSession.authenticated("GET", "/me/credentials", expectedId = id)
            if (MobsterSession.accountId.value == id) methods = result
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { if (MobsterSession.accountId.value == id) methodsError = true }
    }

    fun runAction(action: suspend () -> Unit) {
        if (busy) return
        busy = true
        message = ""
        scope.launch {
            try { action() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: GetCredentialCancellationException) { }
            catch (_: CreateCredentialCancellationException) { }
            catch (_: NoCredentialException) { message = "No Mobster passkey was found on this device." }
            catch (error: AccountError) { message = error.message.orEmpty() }
            catch (_: Exception) { message = "Couldn’t connect or finish sign-in. Please try again." }
            finally { busy = false }
        }
    }

    suspend fun credentialChange(action: suspend (String) -> Unit) {
        val id = owner ?: return
        val proof = if (usePasswordProof) {
            val handle = profile?.optString("username").orEmpty().ifBlank { username }
            client.passwordSignIn(handle, proofPassword)
        } else client.passkeySignIn()
        proofPassword = ""
        client.confirm(proof, id)
        action(id)
        MobsterSession.credentialsChanged()
        message = "Sign-in methods updated. Sign in again to continue."
    }

    Surface(modifier = Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().systemBarsPadding().imePadding().verticalScroll(rememberScrollState()).padding(24.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            TextButton(onClick = { activity.finish() }) { Text("Back") }
            Text(if (owner == null) "Sign in to Mobster" else "Your Mobster account",
                style = MaterialTheme.typography.headlineMedium)
            if (owner == null) {
                if (legacy != null) {
                    Text("Add a passkey to keep using your existing Mobster account.")
                    Button(enabled = !busy, onClick = { runAction {
                        val token = legacy.getIdToken(true).await().token ?: throw AccountError(401, "Verify your existing account.")
                        val session = client.signUp(token)
                        MobsterSession.accept(session)
                        FirebaseAuth.getInstance().signOut()
                    } }) { Text("Add a passkey to my account") }
                    TextButton(enabled = !busy, onClick = { runAction {
                        MobsterSession.accept(client.passkeySignIn())
                        FirebaseAuth.getInstance().signOut()
                    } }) { Text("I already have a Mobster passkey") }
                } else if (passwordLogin) {
                    OutlinedTextField(username, { username = it }, label = { Text("Username") }, singleLine = true)
                    SecretField("Password", password) { password = it }
                    Button(enabled = !busy && username.isNotBlank() && password.isNotEmpty(), onClick = { runAction {
                        MobsterSession.accept(client.passwordSignIn(username, password))
                        password = ""
                    } }) { Text("Sign in") }
                    TextButton(onClick = { passwordLogin = false; password = "" }, enabled = !busy) { Text("Use a passkey") }
                } else {
                    Button(enabled = !busy, onClick = { runAction { MobsterSession.accept(client.passkeySignIn()) } }) {
                        Text("Sign in with a passkey")
                    }
                    OutlinedButton(enabled = !busy, onClick = { runAction { MobsterSession.accept(client.signUp()) } }) {
                        Text("Create an account")
                    }
                    TextButton(enabled = !busy, onClick = { passwordLogin = true }) { Text("Use a password") }
                }
            } else {
                val handle = profile?.optString("username").orEmpty()
                if (profile != null && handle.isBlank()) {
                    OutlinedTextField(username, { username = it }, label = { Text("Choose a username") }, singleLine = true)
                    Button(enabled = !busy && username.isNotBlank(), onClick = { runAction {
                        val requestedOwner = owner ?: return@runAction
                        val body = JSONObject().put("username", username)
                        val check = MobsterSession.call("POST", "/auth/usernames/availability", body)
                        if (check.getBoolean("available")) {
                            MobsterSession.authenticated("POST", "/me/username", body, expectedId = requestedOwner)
                            changes++
                        } else {
                            val options = check.getJSONArray("suggestions")
                            suggestions = List(options.length()) { options.getString(it) }
                            message = "That username is taken."
                        }
                    } }) { Text("Claim username") }
                    for (name in suggestions) TextButton(onClick = { username = name }) { Text("@" + name) }
                } else if (handle.isNotEmpty()) Text("@" + handle, style = MaterialTheme.typography.titleMedium)

                val currentProfile = profile
                if (profileError) {
                    Text("Couldn’t load your profile.", color = MaterialTheme.colorScheme.error)
                    OutlinedButton(enabled = !busy, onClick = { changes++ }) { Text("Retry profile") }
                } else if (currentProfile == null) {
                    LinearProgressIndicator(Modifier.fillMaxWidth())
                } else {
                    Text("Profile", style = MaterialTheme.typography.titleMedium)
                    if (editingProfile) {
                        OutlinedTextField(displayNameDraft, { displayNameDraft = it.take(80) },
                            label = { Text("Display name") }, singleLine = true,
                            enabled = !busy, modifier = Modifier.fillMaxWidth())
                        OutlinedTextField(bioDraft, { bioDraft = it.take(500) },
                            label = { Text("Bio") }, minLines = 2, maxLines = 5,
                            enabled = !busy, modifier = Modifier.fillMaxWidth())
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Button(enabled = !busy, onClick = { runAction {
                                val id = owner ?: return@runAction
                                val body = JSONObject().put("displayName", displayNameDraft.trim())
                                    .put("bio", bioDraft.trim())
                                MobsterSession.authenticated("PATCH", "/me/profile", body, expectedId = id)
                                if (MobsterSession.accountId.value == id) {
                                    editingProfile = false
                                    changes++
                                    message = "Profile updated."
                                }
                            } }) { Text("Save profile") }
                            TextButton(enabled = !busy, onClick = { editingProfile = false }) { Text("Cancel") }
                        }
                    } else {
                        Text(currentProfile.optString("displayName"))
                        currentProfile.optString("bio").takeIf { it.isNotBlank() }?.let { Text(it) }
                        OutlinedButton(enabled = !busy, onClick = {
                            displayNameDraft = currentProfile.optString("displayName")
                            bioDraft = currentProfile.optString("bio")
                            editingProfile = true
                        }) { Text("Edit profile") }
                    }
                }

                val info = methods
                if (methodsError) {
                    Text("Couldn’t load your sign-in methods.", color = MaterialTheme.colorScheme.error)
                    OutlinedButton(enabled = !busy, onClick = { changes++ }) { Text("Retry sign-in methods") }
                } else if (info == null) {
                    LinearProgressIndicator(Modifier.fillMaxWidth())
                } else {
                    Text("Sign-in methods", style = MaterialTheme.typography.titleMedium)
                    val keys = info.getJSONArray("passkeys")
                    val hasPassword = info.getBoolean("passwordEnabled")
                    if (hasPassword) {
                        TextButton(enabled = !busy, onClick = { usePasswordProof = !usePasswordProof }) {
                            Text(if (usePasswordProof) "Confirm changes with a passkey" else "Confirm changes with your password")
                        }
                        if (usePasswordProof) SecretField("Current password", proofPassword) { proofPassword = it }
                    }
                    for (i in 0 until keys.length()) {
                        val key = keys.getJSONObject(i)
                        val label = key.optString("displayName").takeUnless { it.isBlank() || it == "null" }
                            ?: ("Passkey · " + key.getString("createdAt").take(10))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text(label, Modifier.weight(1f))
                            if (keys.length() > 1 || hasPassword) TextButton(enabled = !busy, onClick = { runAction {
                                credentialChange { id -> MobsterSession.authenticated("DELETE",
                                    "/me/passkeys/" + key.getString("credentialId"), expectedId = id) }
                            } }) { Text("Remove") }
                        }
                    }
                    OutlinedButton(enabled = !busy, onClick = { runAction { credentialChange { id -> client.addPasskey(id) } } }) {
                        Text("Add a passkey")
                    }
                    if (showPasswordEditor) {
                        SecretField("New password", newPassword) { newPassword = it }
                        Text("Use at least 12 characters.", style = MaterialTheme.typography.bodySmall)
                        Button(enabled = !busy && newPassword.length >= 12, onClick = { runAction {
                            credentialChange { id -> MobsterSession.authenticated("POST", "/auth/password",
                                JSONObject().put("password", newPassword), id) }
                        } }) { Text("Save password") }
                    } else if (handle.isNotBlank()) TextButton(enabled = !busy, onClick = { showPasswordEditor = true }) {
                        Text(if (hasPassword) "Change password" else "Add a password")
                    }
                    if (hasPassword && keys.length() > 0) TextButton(enabled = !busy, onClick = { runAction {
                        credentialChange { id -> MobsterSession.authenticated("POST", "/auth/password",
                            JSONObject().put("password", JSONObject.NULL), id) }
                    } }) { Text("Remove password") }
                }
                TextButton(enabled = !busy, onClick = { runAction { MobsterSession.signOut() } }) { Text("Sign out") }
            }
            if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (message.isNotEmpty()) Text(message, style = MaterialTheme.typography.bodyMedium)
        }
    }
}

@Composable
private fun SecretField(label: String, value: String, change: (String) -> Unit) {
    OutlinedTextField(value, change, label = { Text(label) }, singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
        visualTransformation = PasswordVisualTransformation())
}
