package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import java.io.IOException
import java.net.SocketTimeoutException
import java.util.concurrent.CancellationException

class SignupEmailDeliveryTest {
    @Test fun acceptedRequestEnablesCodeEntryWithoutReplay() = runBlocking {
        val base = SignupEmailDelivery()
        var sends = 0
        val result = base.attempt("accepted") { id ->
            assertEquals("accepted", id)
            sends++
        }
        assertFalse(base.hasChallenge)
        assertTrue(result.hasChallenge)
        assertTrue(result.confirmed)
        assertEquals("accepted", result.requestId)
        assertEquals(1, sends)
    }

    @Test fun lostResponseRetainsExactChallengeAndNeverResendsAutomatically() = runBlocking {
        var sends = 0
        val result = SignupEmailDelivery().attempt("possibly-delivered") {
            sends++
            throw SocketTimeoutException()
        }
        assertEquals(1, sends)
        assertTrue(result.hasChallenge)
        assertFalse(result.confirmed)
        assertEquals("possibly-delivered", result.requestId)
        assertEquals(60, SignupEmailDelivery.RESEND_SECONDS)
    }

    @Test fun rejectedResendDoesNotReplacePreviousChallenge() = runBlocking {
        val previous = SignupEmailDelivery("previous", confirmed = true)
        var selected = previous
        try {
            selected = previous.attempt("rejected") { throw IllegalStateException("rate limited") }
            fail("Rejection should propagate")
        } catch (_: IllegalStateException) {}
        assertEquals(previous, selected)
        val replacement = previous.attempt("new") { throw IOException() }
        assertEquals("new", replacement.requestId)
        assertFalse(replacement.confirmed)
    }

    @Test fun cancellationIsNotReportedAsDelivery() = runBlocking {
        try {
            SignupEmailDelivery().attempt("cancelled") { throw CancellationException("cancelled") }
            fail("Cancellation must propagate")
        } catch (_: CancellationException) {}
    }

    @Test fun longerReadBudgetOnlyAppliesToSignupRoutes() {
        assertEquals(90L, SignupEmailDelivery.READ_TIMEOUT_SECONDS)
        assertEquals(120L, SignupEmailDelivery.CALL_TIMEOUT_SECONDS)
        assertTrue(SignupEmailDelivery.usesColdStartBudget("POST", "/auth/signup/email/send"))
        assertTrue(SignupEmailDelivery.usesColdStartBudget("POST", "/auth/signup/email/verify"))
        listOf("/feed", "/community/comments", "/auth/password/login", "/me/uploads/policy").forEach {
            assertFalse(SignupEmailDelivery.usesColdStartBudget("POST", it))
        }
        assertFalse(SignupEmailDelivery.usesColdStartBudget("GET", "/auth/signup/email/send"))
    }
}
