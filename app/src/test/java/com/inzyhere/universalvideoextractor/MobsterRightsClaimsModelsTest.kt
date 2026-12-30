package com.inzyhere.universalvideoextractor

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class MobsterRightsClaimsModelsTest {
    private val ref="11111111-1111-4111-8111-111111111111"
    private val source="22222222-2222-4222-8222-222222222222"
    private val target="33333333-3333-4333-8333-333333333333"
    private val claimId="44444444-4444-4444-8444-444444444444"
    private val reference=RightsClaimReference(ref,source,2,"WORLD","2027-01-02","owns")
    private val candidate=RightsClaimCandidate(target,"video","Synthetic","2026-12-30T00:00:00Z")

    @Test fun submissionBindsReferenceRevisionAndIncludesOnlyAttestationFields(){
        val result=RightsClaimModels.submission(reference,candidate,"Synthetic statement","a".repeat(64),true)
        assertEquals(setOf("referenceId","candidateId","expectedReferenceRevision","statement","evidenceSha256","attested"),result.keys().asSequence().toSet())
        assertEquals(2L,result.getLong("expectedReferenceRevision"))
        assertThrows(IllegalArgumentException::class.java){RightsClaimModels.submission(reference,candidate,"x","a".repeat(64),false)}
        assertThrows(IllegalArgumentException::class.java){RightsClaimModels.submission(reference,candidate,"x","invalid",true)}
    }
    @Test fun candidateResponseRequiresExactReferenceAndNonVerdictStatus(){
        val row=JSONObject().put("contentId",target).put("mediaType","video").put("title","Synthetic")
            .put("createdAt","2026-12-30T00:00:00Z").put("status","candidate_only")
        val data=JSONObject().put("referenceId",ref).put("referenceRevision",2).put("items",JSONArray().put(row)).put("nextCursor",JSONObject.NULL)
        assertEquals(target,RightsClaimModels.candidates(data,reference).items.single().id)
        assertThrows(IllegalArgumentException::class.java){RightsClaimModels.candidates(data.put("referenceRevision",3),reference)}
        data.put("referenceRevision",2);row.put("status","infringement")
        assertThrows(IllegalArgumentException::class.java){RightsClaimModels.candidates(data,reference)}
    }
    @Test fun claimOnlyMetadataAndCurrentRevision(){
        val row=JSONObject().put("claimId",claimId).put("referenceId",ref).put("candidateId",target).put("referenceRevision",2)
            .put("revision",1).put("state","submitted").put("territory","WORLD").put("rightsBasis","owns").put("status","claim_only")
            .put("createdAt","2026-12-30T00:00:00Z").put("expiresAt","2027-03-30T00:00:00Z")
        assertEquals("submitted",RightsClaimModels.claim(row).state)
        assertEquals("needs_documentation",RightsClaimModels.claim(row.put("reviewState","needs_documentation").put("reviewReason","document_digest_only")).reviewState)
        assertThrows(IllegalArgumentException::class.java){RightsClaimModels.claim(row.put("state","removed"))}
    }
}
