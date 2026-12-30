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
    @Test fun moderationEnvelopeUsesDistinctSeenKey(){
        val envelope=NativePushEnvelope.parse(valid+("schema" to NativePushEnvelope.MODERATION_SCHEMA))!!
        assertTrue(envelope.moderation)
        assertEquals("moderation:"+notice,envelope.seenKey)
        assertEquals(notice,NativePushEnvelope.parse(valid)!!.seenKey)
        assertNull(NativePushEnvelope.parse(valid+("schema" to NativePushEnvelope.MODERATION_SCHEMA)+("policy" to "private")))
    }
    @Test fun genericStatusEnvelopeIsDistinctAndOpaque(){
        val envelope=NativePushEnvelope.parse(valid+("schema" to NativePushEnvelope.STATUS_SCHEMA))!!
        assertTrue(envelope.statusUpdate)
        assertFalse(envelope.moderation)
        assertEquals("status:"+notice,envelope.seenKey)
        assertNull(NativePushEnvelope.parse(valid+("schema" to NativePushEnvelope.STATUS_SCHEMA)+("destination" to "rights_claims")))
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
