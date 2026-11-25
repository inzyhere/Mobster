package com.inzyhere.universalvideoextractor

import android.app.Activity
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.PhoneAuthOptions
import com.google.firebase.auth.PhoneAuthProvider
import com.google.firebase.auth.PhoneMultiFactorGenerator
import com.google.firebase.auth.PhoneMultiFactorInfo
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await
import java.util.concurrent.TimeUnit

@Composable
fun MobsterTwoFactorSection() {
    val context = LocalContext.current
    val activity = context as? Activity
    val auth = remember { FirebaseAuth.getInstance() }
    val scope = rememberCoroutineScope()
    val uid = auth.currentUser?.uid
    val user = auth.currentUser
    var enabled by remember(uid) {
        mutableStateOf(user?.multiFactor?.enrolledFactors?.any { it is PhoneMultiFactorInfo } == true)
    }
    var phone by remember { mutableStateOf("+91") }
    var otp by remember { mutableStateOf("") }
    var verificationId by remember { mutableStateOf<String?>(null) }
    var showOtp by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf<String?>(null) }
    var failure by remember { mutableStateOf<String?>(null) }

    Column(verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
        Text("Two-factor authentication", style = androidx.compose.material3.MaterialTheme.typography.titleMedium)
        Text(
            if (enabled) "A second verification step is enabled for this account."
            else "Add a second verification step to protect your account.",
            style = androidx.compose.material3.MaterialTheme.typography.bodySmall,
            color = androidx.compose.material3.MaterialTheme.colorScheme.onSurfaceVariant
        )
        if (enabled) {
            OutlinedButton(
                onClick = {
                    val expectedUid = uid ?: return@OutlinedButton
                    busy = true
                    failure = null
                    scope.launch {
                        try {
                            val current = FirebaseAuth.getInstance().currentUser
                                ?: throw IllegalStateException("Sign in again to change account security.")
                            if (current.uid != expectedUid) throw IllegalStateException("The signed-in account changed.")
                            val factors = current.multiFactor.enrolledFactors.filterIsInstance<PhoneMultiFactorInfo>()
                            factors.forEach { current.multiFactor.unenroll(it).await() }
                            enabled = false
                            message = "Two-factor authentication disabled."
                        } catch (error: Exception) {
                            failure = error.localizedMessage ?: "Could not update two-factor authentication."
                        } finally { busy = false }
                    }
                },
                enabled = !busy,
                modifier = Modifier.fillMaxWidth()
            ) { Text("Turn off two-factor authentication") }
        } else {
            OutlinedTextField(
                value = phone, onValueChange = { phone = it.take(16) },
                modifier = Modifier.fillMaxWidth(), singleLine = true,
                label = { Text("Second-factor phone number") },
                placeholder = { Text("+91 9876543210") }
            )
            Button(
                onClick = {
                    val expectedUid = uid
                    val host = activity
                    val normalized = phone.filter { it.isDigit() || it == '+' }
                    if (expectedUid == null || host == null) {
                        failure = "Sign in before enabling two-factor authentication."
                    } else if (!normalized.matches(Regex("^\\+[1-9][0-9]{7,14}$"))) {
                        failure = "Enter a valid phone number with country code."
                    } else if (normalized == auth.currentUser?.phoneNumber) {
                        failure = "Use a different phone number from the one linked for sign-in."
                    } else {
                        busy = true
                        failure = null
                        val callbacks = object : PhoneAuthProvider.OnVerificationStateChangedCallbacks() {
                            override fun onVerificationCompleted(credential: com.google.firebase.auth.PhoneAuthCredential) {
                                scope.launch {
                                    try {
                                        val current = FirebaseAuth.getInstance().currentUser
                                            ?: throw IllegalStateException("Sign in again.")
                                        if (current.uid != expectedUid) throw IllegalStateException("The signed-in account changed.")
                                        current.multiFactor.enroll(
                                            PhoneMultiFactorGenerator.getAssertion(credential),
                                            "Mobster phone"
                                        ).await()
                                        enabled = true
                                        message = "Two-factor authentication enabled."
                                    } catch (error: Exception) {
                                        failure = error.localizedMessage ?: "Could not enable two-factor authentication."
                                    } finally { busy = false }
                                }
                            }
                            override fun onVerificationFailed(error: com.google.firebase.FirebaseException) {
                                busy = false
                                failure = error.localizedMessage ?: "Could not send the verification code."
                            }
                            override fun onCodeSent(id: String, token: PhoneAuthProvider.ForceResendingToken) {
                                verificationId = id
                                showOtp = true
                                busy = false
                            }
                        }
                        scope.launch {
                            try {
                                val current = FirebaseAuth.getInstance().currentUser
                                    ?: throw IllegalStateException("Sign in again.")
                                if (current.uid != expectedUid) throw IllegalStateException("The signed-in account changed.")
                                val session = current.multiFactor.session.await()
                                val options = PhoneAuthOptions.newBuilder(auth)
                                    .setPhoneNumber(normalized)
                                    .setTimeout(60L, TimeUnit.SECONDS)
                                    .setActivity(host)
                                    .setMultiFactorSession(session)
                                    .setCallbacks(callbacks)
                                    .build()
                                PhoneAuthProvider.verifyPhoneNumber(options)
                            } catch (error: Exception) {
                                busy = false
                                failure = error.localizedMessage ?: "Could not start two-factor enrollment."
                            }
                        }
                    }
                },
                enabled = !busy,
                modifier = Modifier.fillMaxWidth()
            ) { Text("Enable two-factor authentication") }
        }
        if (busy) CircularProgressIndicator()
        message?.let { Text(it, color = androidx.compose.material3.MaterialTheme.colorScheme.primary) }
        failure?.let { Text(it, color = androidx.compose.material3.MaterialTheme.colorScheme.error) }
    }

    if (showOtp) {
        AlertDialog(
            onDismissRequest = { if (!busy) showOtp = false },
            title = { Text("Verify second factor") },
            text = {
                OutlinedTextField(
                    value = otp, onValueChange = { otp = it.filter(Char::isDigit).take(8) },
                    singleLine = true, label = { Text("SMS verification code") }
                )
            },
            confirmButton = {
                TextButton(
                    enabled = !busy,
                    onClick = {
                        val id = verificationId
                        val expectedUid = uid
                        if (id.isNullOrBlank() || expectedUid == null || otp.length !in 4..8) {
                            failure = "Enter the verification code."
                        } else {
                            busy = true
                            scope.launch {
                                try {
                                    val current = FirebaseAuth.getInstance().currentUser
                                        ?: throw IllegalStateException("Sign in again.")
                                    if (current.uid != expectedUid) throw IllegalStateException("The signed-in account changed.")
                                    val credential = PhoneAuthProvider.getCredential(id, otp)
                                    current.multiFactor.enroll(
                                        PhoneMultiFactorGenerator.getAssertion(credential),
                                        "Mobster phone"
                                    ).await()
                                    enabled = true
                                    showOtp = false
                                    message = "Two-factor authentication enabled."
                                } catch (error: Exception) {
                                    failure = error.localizedMessage ?: "The code could not be verified."
                                } finally { busy = false }
                            }
                        }
                    }
                ) { Text("Verify and enable") }
            },
            dismissButton = { TextButton(onClick = { showOtp = false }) { Text("Cancel") } }
        )
    }
}
