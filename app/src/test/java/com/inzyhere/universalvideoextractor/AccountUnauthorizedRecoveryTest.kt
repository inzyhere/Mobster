package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test

class AccountUnauthorizedRecoveryTest {
    private fun rejected() = AccountError(401, "rejected", "unauthorized")

    @Test fun safeReadsRotateAndReplayExactlyOnce() = runBlocking {
        for (method in listOf("GET", "HEAD")) {
            var rotations = 0
            var replays = 0
            val result = recoverRejectedAccountRequest(method, rejected(), null,
                rotate = { rotations++; "new-token" },
                replay = { token -> replays++; token })
            assertEquals("new-token", result)
            assertEquals(1, rotations)
            assertEquals(1, replays)
        }
    }

    @Test fun mutationsRotateButDoNotReplay() = runBlocking {
        for (method in listOf("POST", "PUT", "PATCH", "DELETE")) {
            val failure = rejected()
            var rotations = 0
            val result = runCatching {
                recoverRejectedAccountRequest(method, failure, null,
                    rotate = { rotations++; "new-token" },
                    replay = { error("must not replay mutation") })
            }
            assertSame(failure, result.exceptionOrNull())
            assertEquals(1, rotations)
        }
    }

    @Test fun staleGuardAfterRotationRejectsWithoutReplay() = runBlocking {
        var valid = true
        val failure = runCatching {
            recoverRejectedAccountRequest("GET", rejected(), { valid },
                rotate = { valid = false; "new-token" },
                replay = { error("must not replay stale read") })
        }.exceptionOrNull() as AccountError
        assertEquals(409, failure.status)
        assertEquals("stale_push_request", failure.code)
    }

    @Test fun nonUnauthorizedDoesNotRotateAndSecondRejectionIsNotRetried() = runBlocking {
        val other = AccountError(429, "limited", "rate_limit")
        val result = runCatching {
            recoverRejectedAccountRequest("GET", other, null,
                rotate = { error("must not rotate") }, replay = { error("must not replay") })
        }
        assertSame(other, result.exceptionOrNull())
        val second = rejected()
        var rotations = 0
        val repeated = runCatching {
            recoverRejectedAccountRequest("GET", rejected(), null,
                rotate = { rotations++; "new-token" }, replay = { throw second })
        }
        assertSame(second, repeated.exceptionOrNull())
        assertEquals(1, rotations)
    }

    @Test fun failedRefreshDoesNotReplay() = runBlocking {
        val unavailable = AccountError(503, "unavailable")
        val result = runCatching {
            recoverRejectedAccountRequest<String, String>("GET", rejected(), null,
                rotate = { throw unavailable }, replay = { error("must not replay") })
        }
        assertSame(unavailable, result.exceptionOrNull())
    }
}
