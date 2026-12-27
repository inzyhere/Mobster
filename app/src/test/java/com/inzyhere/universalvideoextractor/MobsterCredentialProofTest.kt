package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MobsterCredentialProofTest {
    @Test fun passwordOnlyNeverOpensExistingPasskeyPicker() {
        assertEquals(MobsterCredentialProof.PASSWORD, mobsterCredentialProof(true, 0, false))
        assertEquals(MobsterCredentialProof.PASSWORD, mobsterCredentialProof(true, 0, true))
    }
    @Test fun passkeyOnlyNeverRequestsPassword() {
        assertEquals(MobsterCredentialProof.PASSKEY, mobsterCredentialProof(false, 1, true))
        assertEquals(MobsterCredentialProof.PASSKEY, mobsterCredentialProof(false, 1, false))
    }
    @Test fun bothRespectExplicitChoice() {
        assertEquals(MobsterCredentialProof.PASSWORD, mobsterCredentialProof(true, 2, true))
        assertEquals(MobsterCredentialProof.PASSKEY, mobsterCredentialProof(true, 2, false))
    }
    @Test fun noMethodsFailsClosed() {
        assertNull(mobsterCredentialProof(false, 0, true))
        assertNull(mobsterCredentialProof(false, 0, false))
    }
    @Test fun passkeySetupAppearsOnlyForPasswordAccountWithoutPasskeys() {
        assertTrue(mobsterShouldOfferPasskeySetup(true, 0))
        assertFalse(mobsterShouldOfferPasskeySetup(true, 1))
        assertFalse(mobsterShouldOfferPasskeySetup(false, 1))
        assertFalse(mobsterShouldOfferPasskeySetup(true, 2))
        assertFalse(mobsterShouldOfferPasskeySetup(false, 0))
        assertFalse(mobsterShouldOfferPasskeySetup(true, -1))
    }
}
