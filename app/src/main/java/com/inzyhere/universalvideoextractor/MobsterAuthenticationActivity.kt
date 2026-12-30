package com.inzyhere.universalvideoextractor

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.Security
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.credentials.exceptions.CreateCredentialCancellationException
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.NoCredentialException
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.EmailAuthProvider
import com.google.firebase.auth.FirebaseAuthMultiFactorException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await
import org.json.JSONObject

class MobsterAuthenticationActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { MobsterAppTheme { AccountScreen(this) } }
    }
    companion object {
        const val EXTRA_FIRST_LAUNCH = "mobster.auth.FIRST_LAUNCH"
    }
}

@Composable
private fun AccountScreen(activity: MobsterAuthenticationActivity) {
    val client = remember(activity) { MobsterAccountClient(activity) }
    val owner by MobsterSession.accountId.collectAsState()
    val scope = rememberCoroutineScope()
    val legacyAuth = remember { FirebaseAuth.getInstance() }
    var legacy by remember { mutableStateOf(legacyAuth.currentUser?.takeUnless { it.isAnonymous }) }
    DisposableEffect(legacyAuth) {
        val listener = FirebaseAuth.AuthStateListener { auth ->
            legacy = auth.currentUser?.takeUnless { it.isAnonymous }
        }
        legacyAuth.addAuthStateListener(listener)
        onDispose { legacyAuth.removeAuthStateListener(listener) }
    }
    val legacyUid = legacy?.uid
    var legacyPassword by remember(legacyUid, owner) { mutableStateOf("") }
    var legacyNeedsProof by remember(legacyUid, owner) { mutableStateOf(false) }
    var useLegacyPassword by remember(legacyUid, owner) { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    var passwordLogin by remember(owner) { mutableStateOf(false) }
    var passkeySignup by remember(owner) { mutableStateOf(false) }
    var username by remember(owner) { mutableStateOf("") }
    var password by remember(owner) { mutableStateOf("") }
    var newPassword by remember(owner) { mutableStateOf("") }
    var proofPassword by remember(owner) { mutableStateOf("") }
    var preferPasswordProof by remember(owner) { mutableStateOf(true) }
    var pendingCredentialChange by remember(owner) { mutableStateOf<(suspend (String) -> Unit)?>(null) }
    var showPasswordEditor by remember(owner) { mutableStateOf(false) }
    var profile by remember(owner) { mutableStateOf<JSONObject?>(null) }
    var methods by remember(owner) { mutableStateOf<JSONObject?>(null) }
    var authenticatorStatus by remember(owner) { mutableStateOf<JSONObject?>(null) }
    var profileError by remember(owner) { mutableStateOf(false) }
    var methodsError by remember(owner) { mutableStateOf(false) }
    var editingProfile by remember(owner) { mutableStateOf(false) }
    var displayNameDraft by remember(owner) { mutableStateOf("") }
    var bioDraft by remember(owner) { mutableStateOf("") }
    var changes by remember { mutableIntStateOf(0) }
    var suggestions by remember(username) { mutableStateOf(emptyList<String>()) }

    val firstLaunch = activity.intent.getBooleanExtra(MobsterAuthenticationActivity.EXTRA_FIRST_LAUNCH, false)
    val accountConfigured = BuildConfig.MOBSTER_ACCOUNT_API_URL.isNotBlank()
    LaunchedEffect(owner, firstLaunch) {
        if (firstLaunch && owner != null) activity.finish()
    }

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
        if (MobsterSession.accountId.value != id) return@LaunchedEffect
        try {
            val status = MobsterSession.authenticated("GET","/me/security/totp",expectedId=id)
            if (MobsterSession.accountId.value == id) authenticatorStatus=status
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_:Exception) { if (MobsterSession.accountId.value == id) authenticatorStatus=null }
    }

    fun runAction(requireBackend: Boolean = true, action: suspend () -> Unit) {
        if (busy) return
        if (requireBackend && !accountConfigured) { message = "Account service is not connected in this build."; return }
        busy = true
        message = ""
        scope.launch {
            try { action() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: GetCredentialCancellationException) { message = "Passkey sign-in was cancelled or interrupted. Try again." }
            catch (_: CreateCredentialCancellationException) { message = "Passkey creation was cancelled or interrupted. Try again." }
            catch (_: NoCredentialException) { message = "No matching credential was found on this device." }
            catch (_: FirebaseAuthMultiFactorException) {
                message = "Your existing account requires additional verification. Complete it using your existing account sign-in before transferring."
            }
            catch (error: AccountError) { message = error.message.orEmpty() }
            catch (error: Exception) {
                android.util.Log.w("MobsterPasskey", "Account action failed: ${error.javaClass.simpleName}")
                message = "Couldn’t connect or finish the account action. Please try again."
            }
            finally { busy = false }
        }
    }

    suspend fun legacyToken(expectedUid: String): String {
        val current = legacyAuth.currentUser?.takeIf { !it.isAnonymous && it.uid == expectedUid }
            ?: throw AccountError(401, "Your existing account changed. Start again.")
        val token = current.getIdToken(true).await()
        if (legacyAuth.currentUser?.uid != expectedUid)
            throw AccountError(401, "Your existing account changed. Start again.")
        // Firebase authTimestamp is the original authentication time, not
        // the time a refreshed ID token was issued.
        val age = System.currentTimeMillis() / 1000L - token.authTimestamp
        if (age !in 0L..240L) {
            legacyNeedsProof = true
            throw AccountError(401, "Verify your existing account before transferring it.")
        }
        return token.token ?: throw AccountError(401, "Verify your existing account.")
    }

    suspend fun migrateExisting(expectedUid: String) {
        val session = client.migrate { legacyToken(expectedUid) }
        if (legacyAuth.currentUser?.uid != expectedUid || MobsterSession.accountId.value != null)
            throw AccountError(409, "Account changed. Sign in using the Mobster passkey you just created.")
        MobsterSession.accept(session)
        legacyAuth.signOut()
        legacyPassword = ""
    }

    fun requestCredentialChange(action: suspend (String) -> Unit) {
        if (busy || owner == null || methods == null) return
        proofPassword = ""
        preferPasswordProof = true
        message = ""
        pendingCredentialChange = action
    }

    suspend fun credentialChange(method: MobsterCredentialProof, secret: String, action: suspend (String) -> Unit) {
        val id = owner ?: return
        val handle = profile?.optString("username").orEmpty()
        val proof = when (method) {
            MobsterCredentialProof.PASSWORD -> {
                if (handle.isBlank()) throw AccountError(400, "Load your account profile before confirming with your password.")
                client.passwordSignIn(handle, secret)
            }
            MobsterCredentialProof.PASSKEY -> client.passkeySignIn(handle.takeIf { it.isNotBlank() })
        }
        client.confirm(proof, id)
        action(id)
        // Credential changes deliberately revoke server sessions.
        MobsterSession.credentialsChanged()
        newPassword = ""
        message = "Sign-in methods updated. Sign in again to continue."
    }

    val pending = pendingCredentialChange
    if (pending != null && owner != null) {
        val hasPassword = methods?.optBoolean("passwordEnabled") == true
        val keyCount = methods?.optJSONArray("passkeys")?.length() ?: 0
        val method = mobsterCredentialProof(hasPassword, keyCount, preferPasswordProof)
        val handleReady = !profile?.optString("username").isNullOrBlank()
        fun dismissConfirmation() {
            pendingCredentialChange = null
            proofPassword = ""
        }
        Dialog(onDismissRequest = { dismissConfirmation() },
            properties = DialogProperties(usePlatformDefaultWidth = false)) {
            Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                Column(Modifier.fillMaxSize().systemBarsPadding().imePadding().padding(horizontal = MobsterSpacing.md)) {
                    Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), verticalAlignment = Alignment.CenterVertically) {
                        IconButton(onClick = { dismissConfirmation() }) { Icon(Icons.Outlined.Close, "Cancel confirmation") }
                        Text("Confirm identity", style = MaterialTheme.typography.titleLarge)
                    }
                    Column(Modifier.fillMaxWidth().weight(1f).verticalScroll(rememberScrollState()).padding(vertical = MobsterSpacing.md),
                        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                        val handle = profile?.optString("username").orEmpty()
                        val displayName = profile?.optString("displayName").orEmpty()
                        MobsterListRow(Icons.Outlined.Person, displayName.ifBlank { "Your account" },
                            subtitle = handle.takeIf { it.isNotBlank() }?.let { "@$it" })
                        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                        Text("Verify an existing sign-in method before changing your account security.")
                        if (method == MobsterCredentialProof.PASSWORD) {
                            SecretField("Current password", proofPassword) { proofPassword = it }
                            if (!handleReady) Text("Your profile must finish loading first.")
                        } else if (method == MobsterCredentialProof.PASSKEY) {
                            MobsterListRow(Icons.Outlined.Security, "Verify an existing passkey",
                                subtitle = "Android will request your existing Mobster passkey. This is confirmation, not a new sign-in.")
                        } else Text("No existing sign-in method is available. Reload your account.")
                        if (hasPassword && keyCount > 0) {
                            TextButton(onClick = {
                                preferPasswordProof = !preferPasswordProof
                                proofPassword = ""
                            }) { Text(if (method == MobsterCredentialProof.PASSWORD) "Use existing passkey instead" else "Use password instead") }
                        }
                    }
                Button(modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp), shape = RoundedCornerShape(24.dp), enabled = !busy && method != null &&
                    (method != MobsterCredentialProof.PASSWORD || (handleReady && proofPassword.isNotEmpty())),
                    onClick = {
                        val selected = method ?: return@Button
                        val secret = proofPassword
                        dismissConfirmation()
                        runAction { credentialChange(selected, secret, pending) }
                    }) { Text("Confirm") }

                    Spacer(Modifier.height(MobsterSpacing.xs))
                }
            }
        }
    }

    val signedOut = owner == null
    fun closeAccountTask() {
        if (passwordLogin || passkeySignup) {
            passwordLogin = false; passkeySignup = false
            password = ""; message = ""
        } else activity.finish()
    }
    BackHandler(enabled = signedOut && (passwordLogin || passkeySignup)) { closeAccountTask() }
    Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        Column(Modifier.fillMaxSize().systemBarsPadding().imePadding().padding(horizontal = MobsterSpacing.md)) {
            Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = { closeAccountTask() }) {
                    Icon(if (signedOut && !passwordLogin && !passkeySignup) Icons.Outlined.Close else Icons.Outlined.ArrowBack,
                        contentDescription = if (signedOut && !passwordLogin && !passkeySignup) "Skip sign-in" else "Back")
                }
                if (!signedOut) Text("Account security", style = MaterialTheme.typography.titleLarge)
            }
            Column(Modifier.fillMaxWidth().weight(1f).verticalScroll(rememberScrollState())
                .padding(vertical = MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
            if (signedOut) {
                Spacer(Modifier.height(16.dp))
                Text("Mobster", style = MaterialTheme.typography.headlineLarge, fontWeight = FontWeight.Bold)
                Text(if (passwordLogin) "Sign in with password"
                    else if (passkeySignup) "Create account" else if (legacyUid != null) "Secure your account" else "Your account",
                    style = MaterialTheme.typography.headlineSmall)
            }
            if (owner == null) {
                if (legacyUid != null && !passwordLogin) {
                    Text("Verify your existing account to set up a Mobster passkey.")
                    val hasGoogle = legacy?.providerData?.any { it.providerId == "google.com" } == true
                    val hasPassword = legacy?.providerData?.any { it.providerId == "password" } == true
                    if (!legacyNeedsProof) {
                        Button(enabled = accountConfigured && !busy, onClick = { runAction { migrateExisting(legacyUid) } }) {
                            Text("Add a passkey to my account")
                        }
                    } else {
                        Text("Recent verification is required for this transfer.")
                        if (hasPassword) {
                            TextButton(enabled = accountConfigured && !busy, onClick = { useLegacyPassword = !useLegacyPassword }) {
                                Text("Verify existing password")
                            }
                            if (useLegacyPassword) {
                                SecretField("Existing account password", legacyPassword) { legacyPassword = it }
                                Button(enabled = accountConfigured && !busy && legacyPassword.isNotEmpty(), onClick = { runAction {
                                    val current = legacyAuth.currentUser?.takeIf { it.uid == legacyUid }
                                        ?: throw AccountError(401, "Existing account changed.")
                                    val email = current.email ?: throw AccountError(401, "Existing password sign-in is unavailable.")
                                    val secret = legacyPassword
                                    legacyPassword = ""
                                    current.reauthenticate(EmailAuthProvider.getCredential(email, secret)).await()
                                    migrateExisting(legacyUid)
                                } }) { Text("Verify and transfer") }
                            }
                        }
                        if (hasGoogle) {
                            OutlinedButton(enabled = accountConfigured && !busy, onClick = { runAction {
                                val current = MobsterBackend.reauthenticate(activity)
                                if (current.uid != legacyUid || legacyAuth.currentUser?.uid != legacyUid)
                                    throw AccountError(401, "Choose the Google account linked to your existing account.")
                                migrateExisting(legacyUid)
                            } }) { Text("Verify linked Google account for transfer") }
                        }
                        if (!hasPassword && !hasGoogle) Text("Complete verification using your existing account sign-in, then return here. We will not create a replacement account.")
                        TextButton(enabled = accountConfigured && !busy, onClick = { runAction { migrateExisting(legacyUid) } }) {
                            Text("Retry transfer")
                        }
                    }
                    TextButton(enabled = accountConfigured && !busy, onClick = { runAction {
                        val session = client.passkeySignIn()
                        MobsterSession.accept(session)
                        legacyAuth.signOut()
                    } }) { Text("I already have a Mobster passkey") }
                    TextButton(enabled = accountConfigured && !busy, onClick = { passwordLogin = true }) { Text("Use my Mobster password") }
                } else if (passwordLogin) {
                    TextField(username, { username = it }, label = { Text("Username") },
                        singleLine = true, enabled = accountConfigured && !busy, modifier = Modifier.fillMaxWidth(),
                        colors = accountFieldColors())
                    SecretField("Password", password) { password = it }
                    if (legacyUid == null) TextButton(enabled = accountConfigured && !busy, onClick = {
                        passwordLogin = false; passkeySignup = true; password = ""; message = ""
                    }) { Text("Create account") }
                    TextButton(onClick = { passwordLogin = false; password = ""; message = "" },
                        enabled = accountConfigured && !busy) { Text("Use a passkey") }
                } else if (passkeySignup) {
                    MobsterSignupWizard(activity, client, accountConfigured) { session ->
                        MobsterSession.accept(session)
                        legacyAuth.signOut()
                    }
                } else {
                    Text("Sign in or create an account to continue. Your private library helps personalize recommendations across devices.",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    val available = accountConfigured && !busy
                    MobsterListRow(Icons.Outlined.Security, "Use a passkey", subtitle = "Sign in on this device",
                        horizontalPadding = 0.dp, onClick = if (available) ({ runAction { MobsterSession.accept(client.passkeySignIn()) } }) else null)
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    MobsterListRow(Icons.Outlined.Person, "Create account",
                        horizontalPadding = 0.dp, onClick = if (available) ({ passkeySignup = true; message = "" }) else null)
                    MobsterListRow(Icons.Outlined.Lock, "Use my password",
                        horizontalPadding = 0.dp, onClick = if (available) ({ passwordLogin = true }) else null)
                }
            } else {
                val handle = profile?.optString("username").orEmpty()
                if (profile != null && handle.isBlank()) {
                    OutlinedTextField(username, { username = it }, label = { Text("Choose a username") }, singleLine = true)
                    Button(enabled = !busy && username.isNotBlank(), onClick = { runAction {
                        val requestedOwner = owner ?: return@runAction
                        val body = JSONObject().put("username", username)
                        val check = MobsterSession.authenticated("POST", "/auth/usernames/availability", body, expectedId = requestedOwner)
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
                } else if (handle.isNotEmpty()) {
                    val name = profile?.optString("displayName").orEmpty()
                    MobsterListRow(Icons.Outlined.Person, name.ifBlank { "Your account" }, subtitle = "@$handle")
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                }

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
                    if (keys.length() == 0 && !hasPassword) {
                        Text("No usable sign-in method was returned. Retry loading your account before changing credentials.",
                            color = MaterialTheme.colorScheme.error)
                    }
                    for (i in 0 until keys.length()) {
                        val key = keys.getJSONObject(i)
                        val label = key.optString("displayName").takeUnless { it.isBlank() || it == "null" }
                            ?: ("Passkey · " + key.getString("createdAt").take(10))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Icon(Icons.Outlined.Security, null, Modifier.size(24.dp), tint = MaterialTheme.colorScheme.onSurface)
                            Text(label, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                            if (keys.length() > 1 || hasPassword) TextButton(enabled = !busy, onClick = {
                                requestCredentialChange { id -> MobsterSession.authenticated("DELETE",
                                    "/me/passkeys/" + key.getString("credentialId"), expectedId = id) }
                            }) { Text("Remove") }
                        }
                    }
                    OutlinedButton(enabled = !busy && (hasPassword || keys.length() > 0),
                        onClick = { requestCredentialChange { id -> client.addPasskey(id) } }) {
                        Text("Add a passkey")
                    }
                    if (showPasswordEditor) {
                        SecretField("New password", newPassword) { newPassword = it }
                        Text("Use at least 12 characters.", style = MaterialTheme.typography.bodySmall)
                        Button(enabled = !busy && newPassword.toByteArray(Charsets.UTF_8).size in 12..1024 &&
                            (hasPassword || keys.length() > 0), onClick = {
                            requestCredentialChange { id -> MobsterSession.authenticated("POST", "/auth/password",
                                JSONObject().put("password", newPassword), id) }
                        }) { Text("Save password") }
                    } else if (handle.isNotBlank()) TextButton(enabled = !busy, onClick = { showPasswordEditor = true }) {
                        Text(if (hasPassword) "Change password" else "Add a password")
                    }
                    if (hasPassword && keys.length() > 0) TextButton(enabled = !busy, onClick = {
                        requestCredentialChange { id -> MobsterSession.authenticated("POST", "/auth/password",
                            JSONObject().put("password", JSONObject.NULL), id) }
                    }) { Text("Remove password") }
                }
                authenticatorStatus?.let { factor ->
                    HorizontalDivider(color=MaterialTheme.colorScheme.outlineVariant)
                    MobsterListRow(Icons.Outlined.Security,"Authenticator",
                        subtitle=if(factor.optBoolean("enabled")) "On · " + factor.optInt("recoveryCodesRemaining") + " recovery codes"
                        else if(factor.optBoolean("enrollmentAvailable")) "Off" else "Enrollment unavailable")
                    if(factor.optBoolean("enabled")) {
                        TextButton(enabled=!busy,onClick={
                            requestCredentialChange { id ->
                                val result=MobsterSession.authenticated("POST","/me/security/totp/backup-codes",JSONObject(),id)
                                showMobsterRecoveryCodes(activity,result)
                            }
                        }) { Text("Replace recovery codes") }
                        TextButton(enabled=!busy,onClick={
                            requestCredentialChange { id ->
                                MobsterSession.authenticated("POST","/me/security/totp/disable",JSONObject(),id)
                            }
                        }) { Text("Turn off authenticator") }
                    } else if(factor.optBoolean("enrollmentAvailable")) {
                        TextButton(enabled=!busy,onClick={
                            requestCredentialChange { id ->
                                val setup=MobsterSession.authenticated("POST","/me/security/totp/enroll",JSONObject(),id)
                                val result=finishMobsterAuthenticatorSetup(activity,setup){enrollment,code ->
                                    MobsterSession.authenticated("POST","/me/security/totp/confirm",
                                        JSONObject().put("enrollmentId",enrollment).put("code",code),id)
                                }
                                showMobsterRecoveryCodes(activity,result)
                            }
                        }) { Text("Set up authenticator") }
                    }
                }
                TextButton(enabled = !busy, onClick = { runAction(requireBackend = false) { MobsterSession.signOut() } }) { Text("Sign out") }
            }
            if (signedOut && !accountConfigured) {
                Text("Account service unavailable in this build.",
                    style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                TextButton(onClick = { activity.finish() }) { Text("Continue as guest") }
            }
            if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (message.isNotEmpty()) Text(message, style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (signedOut && passwordLogin) {
            Button(modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp), shape = RoundedCornerShape(24.dp),
                enabled = accountConfigured && !busy && username.isNotBlank() && password.isNotEmpty(),
                onClick = { runAction {
                    MobsterSession.accept(client.passwordSignIn(username, password))
                    legacyAuth.signOut()
                    password = ""
                } }) { Text("Sign in") }
        }
        Spacer(Modifier.height(MobsterSpacing.xs))
        }
    }
}

@Composable
private fun SecretField(label: String, value: String, change: (String) -> Unit) {
    TextField(value, change, label = { Text(label) }, singleLine = true,
        modifier = Modifier.fillMaxWidth(), colors = accountFieldColors(),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
        visualTransformation = PasswordVisualTransformation())
}

@Composable
private fun accountFieldColors() = TextFieldDefaults.colors(
    focusedContainerColor = MaterialTheme.colorScheme.background,
    unfocusedContainerColor = MaterialTheme.colorScheme.background,
    focusedIndicatorColor = MaterialTheme.colorScheme.primary,
    unfocusedIndicatorColor = MaterialTheme.colorScheme.outlineVariant
)
