package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterSignupSmsTest {
    private val request = "12345678-abcd-4abc-8def-123456789abc"
    private val message = "Mobster code: 012345\nRef: 12345678abcd\nabcdefghijk"

    @Test fun extractsOnlyMatchingActiveReference() {
        assertEquals("012345", signupSmsCode(message, request))
        assertNull(signupSmsCode(message, "abcdefab-abcd-4abc-8def-123456789abc"))
        assertNull(signupSmsCode(message, ""))
    }
    @Test fun rejectsUnrecognizedAndMalformedMessages() {
        assertNull(signupSmsCode("Bank code 123456", request))
        assertNull(signupSmsCode(message.replace("012345", "12345"), request))
        assertNull(signupSmsCode(message + " extra", request))
    }
}
