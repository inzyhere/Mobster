package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class NativePushSyncPolicyTest {
    @Test fun runtimePermissionIsOnceOnlyAndNeverForced() {
        assertTrue(shouldPromptForNativePush(33, false, false))
        assertFalse(shouldPromptForNativePush(33, true, false))
        assertFalse(shouldPromptForNativePush(33, false, true))
        assertFalse(shouldPromptForNativePush(32, false, false))
    }
    @Test fun retryTransientServerFailuresWithoutManualConfirmation() {
        assertTrue(nativePushRetryable(503, "push_unavailable"))
        assertTrue(nativePushRetryable(429, "rate_limited"))
        assertTrue(nativePushRetryable(500, "internal"))
        assertFalse(nativePushRetryable(401, "unauthorized"))
        assertFalse(nativePushRetryable(400, "invalid"))
        assertFalse(nativePushRetryable(403, "forbidden"))
        assertFalse(nativePushRetryable(409, "stale_push_request"))
    }
}
