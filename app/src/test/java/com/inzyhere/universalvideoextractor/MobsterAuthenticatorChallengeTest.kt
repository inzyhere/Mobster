package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class MobsterAuthenticatorChallengeTest {
    private fun pending() = JSONObject()
        .put("mfaRequired",true)
        .put("challenge","a".repeat(43))
        .put("bindingToken","b".repeat(43))
        .put("expiresInSeconds",180)

    @Test fun ordinaryResponseDoesNotStartFactorFlow() {
        assertNull(MobsterAuthenticatorChallenge.from(JSONObject().put("accountId","synthetic")))
    }

    @Test fun strictPendingResponseNeverContainsSession() {
        assertEquals(180,MobsterAuthenticatorChallenge.from(pending())!!.expiresInSeconds)
        for(key in listOf("accessToken","refreshToken","accountId")){
            assertThrows(IllegalArgumentException::class.java) {
                MobsterAuthenticatorChallenge.from(pending().put(key,"synthetic"))
            }
        }
    }

    @Test fun malformedOrUnboundedChallengeRejected() {
        assertThrows(IllegalArgumentException::class.java){
            MobsterAuthenticatorChallenge.from(pending().put("expiresInSeconds",181))
        }
        assertThrows(IllegalArgumentException::class.java){
            MobsterAuthenticatorChallenge.from(pending().put("bindingToken","short"))
        }
        assertThrows(IllegalArgumentException::class.java){
            MobsterAuthenticatorChallenge.from(pending().put("mfaRequired","true"))
        }
    }

    @Test fun exactlySixAsciiDigits() {
        assertTrue(MobsterAuthenticatorChallenge.validCode("012345"))
        for(code in listOf("12345","1234567","１２３４５６","12 345","12345a"))
            assertFalse(MobsterAuthenticatorChallenge.validCode(code))
    }

    @Test fun setupKeyRequiresLocalTotpProfile() {
        val expected="A".repeat(32)
        val uri="otpauth://totp/Mobster%3Asynthetic?secret="+expected+"&issuer=Mobster&algorithm=SHA1&digits=6&period=30"
        assertEquals(expected,mobsterSetupKey(uri))
        assertThrows(IllegalArgumentException::class.java){mobsterSetupKey(uri.replace("otpauth://","https://"))}
        assertThrows(IllegalArgumentException::class.java){mobsterSetupKey(uri.replace("digits=6","digits=8"))}
        assertThrows(IllegalArgumentException::class.java){mobsterSetupKey(uri.replace("issuer=Mobster","issuer=Unknown"))}
    }
}
