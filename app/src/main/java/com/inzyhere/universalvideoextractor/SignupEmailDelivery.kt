package com.inzyhere.universalvideoextractor

import java.io.IOException

/** Transient signup request identity; never persists email, OTP or a ticket. */
internal data class SignupEmailDelivery(
    val requestId: String = "",
    val confirmed: Boolean = false,
) {
    val hasChallenge: Boolean get() = requestId.isNotEmpty()

    suspend fun attempt(candidateId: String, send: suspend (String) -> Unit): SignupEmailDelivery {
        require(candidateId.isNotBlank())
        val confirmed = try {
            send(candidateId)
            true
        } catch (_: IOException) {
            // An ambiguous transport failure could happen after the provider
            // delivered the OTP. Keep the exact challenge, never auto-replay.
            false
        }
        return SignupEmailDelivery(candidateId, confirmed)
    }

    companion object {
        const val READ_TIMEOUT_SECONDS = 90L
        const val CALL_TIMEOUT_SECONDS = 120L
        const val RESEND_SECONDS = 60

        fun usesColdStartBudget(method: String, path: String): Boolean =
            method == "POST" && path in setOf(
                "/auth/signup/email/send",
                "/auth/signup/email/verify",
                "/auth/usernames/availability",
                "/auth/accounts",
                "/auth/passkeys/signup/verify",
            )
    }
}
