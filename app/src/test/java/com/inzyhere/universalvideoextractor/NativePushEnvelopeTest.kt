package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class NativePushEnvelopeTest {
    private val notice="10000000-0000-4000-8000-000000000001"
    private val binding="10000000-0000-4000-8000-000000000002"
    private val valid=mapOf("schema" to NativePushEnvelope.SCHEMA,"notificationId" to notice,"bindingId" to binding)

    @Test fun opaqueEnvelopeAccepted() {
        assertEquals(NativePushEnvelope(notice,binding),NativePushEnvelope.parse(valid))
    }
    @Test fun unknownSchemaRejected() {
        assertNull(NativePushEnvelope.parse(valid+("schema" to "other")))
    }
    @Test fun missingBindingRejected() {
        assertNull(NativePushEnvelope.parse(valid-"bindingId"))
    }
    @Test fun malformedIdentifierRejected() {
        assertNull(NativePushEnvelope.parse(valid+("notificationId" to "1-1-1-1-1")))
        assertNull(NativePushEnvelope.parse(valid+("bindingId" to "not-a-uuid")))
    }
    @Test fun unexpectedDataRejected() {
        assertNull(NativePushEnvelope.parse(valid+("body" to "private text")))
    }
}
