package com.inzyhere.universalvideoextractor

import java.io.ByteArrayInputStream
import java.io.IOException
import org.junit.Assert.*
import org.junit.Test

class AccountResponseLimitsTest {
    @Test fun endpointBudgets() {
        assertEquals(2 * 1024 * 1024, AccountResponseLimits.successLimit("/search?q=test"))
        assertEquals(2 * 1024 * 1024, AccountResponseLimits.successLimit("/search/history"))
        assertEquals(8 * 1024 * 1024, AccountResponseLimits.successLimit("/feed"))
    }
    @Test fun decodedUtf8UsesByteBudget() {
        val value = "नमस्ते 🌍"
        val bytes = value.toByteArray()
        assertEquals(value, AccountResponseLimits.read(ByteArrayInputStream(bytes), -1, bytes.size))
    }
    @Test fun exactBoundaryIsAccepted() {
        val bytes = ByteArray(8193) { 65 }
        assertEquals(bytes.size, AccountResponseLimits.read(ByteArrayInputStream(bytes), -1, bytes.size).length)
    }
    @Test(expected = IOException::class) fun declaredOversizeIsRejected() {
        AccountResponseLimits.read(ByteArrayInputStream(byteArrayOf()), 65, 64)
    }
    @Test(expected = IOException::class) fun unknownLengthOverflowIsRejected() {
        AccountResponseLimits.read(ByteArrayInputStream(ByteArray(8194)), -1, 8193)
    }
    @Test(expected = IOException::class) fun understatedLengthCannotBypassLimit() {
        AccountResponseLimits.read(ByteArrayInputStream(ByteArray(65)), 1, 64)
    }
    @Test fun emptyBodyIsHandled() {
        assertEquals("", AccountResponseLimits.read(ByteArrayInputStream(byteArrayOf()), 0, 1))
    }
}
