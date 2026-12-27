package com.inzyhere.universalvideoextractor

internal enum class MobsterCredentialProof { PASSWORD, PASSKEY }

// Only offer proof methods that the current account actually owns.
internal fun mobsterCredentialProof(hasPassword: Boolean, passkeyCount: Int, preferPassword: Boolean): MobsterCredentialProof? =
    when {
        hasPassword && (preferPassword || passkeyCount <= 0) -> MobsterCredentialProof.PASSWORD
        passkeyCount > 0 -> MobsterCredentialProof.PASSKEY
        else -> null
    }

// Account security offers initial setup only; existing credentials stay manageable.
internal fun mobsterShouldOfferPasskeySetup(hasPassword: Boolean, passkeyCount: Int): Boolean =
    hasPassword && passkeyCount == 0
