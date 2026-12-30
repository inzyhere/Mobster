package com.inzyhere.universalvideoextractor

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class MobsterModerationNoticeModelsTest {
    private val id="11111111-1111-4111-8111-111111111111"
    private val appeal="22222222-2222-4222-8222-222222222222"
    private fun row()=JSONObject().put("noticeId",id).put("subjectKind","comment").put("subjectId",appeal)
        .put("action","hold").put("policyCode","spam").put("effect","held")
        .put("createdAt","2026-12-30T00:00:00Z").put("read",false)
        .put("appealEligible",true).put("appeal",JSONObject.NULL)
    private fun page(r:JSONObject)=JSONObject().put("items",JSONArray().put(r)).put("nextCursor",JSONObject.NULL)

    @Test fun onlyServerEligibleCurrentHoldCanAppeal() {
        assertTrue(ModerationNotices.page(page(row())).items.single().canAppeal)
        assertFalse(ModerationNotices.page(page(row().put("appealEligible",false))).items.single().canAppeal)
        assertFalse(ModerationNotices.page(page(row().put("action","release").put("effect","released_not_restored"))).items.single().canAppeal)
        val without=row();without.remove("appealEligible")
        assertFalse(ModerationNotices.page(page(without)).items.single().canAppeal)
    }

    @Test fun submittedAppealWithdrawsByRevisionNotActor() {
        val entry=row().put("appeal",JSONObject().put("appealId",appeal).put("state","submitted").put("revision",3))
        val result=ModerationNotices.page(page(entry)).items.single()
        val prior=requireNotNull(result.appeal)
        assertFalse(result.canAppeal); assertTrue(prior.canWithdraw)
        assertEquals(3L,ModerationNotices.withdrawBody(prior.revision).getLong("expectedRevision"))
        val outcome=JSONObject().put("action","overturn").put("reasonCode","mistake_confirmed").put("effect","released_not_restored")
        entry.put("appeal",JSONObject().put("appealId",appeal).put("state","overturned").put("revision",4).put("resolution",outcome))
        val resolved=ModerationNotices.page(page(entry)).items.single().appeal!!
        assertFalse(resolved.canWithdraw); assertEquals("released_not_restored",resolved.resolutionEffect)
    }

    @Test fun rejectInjectedPathsAndInvalidRequests() {
        assertEquals("/me/moderation/notices/$id/appeal",ModerationNotices.path(id,"appeal"))
        for (invalid in listOf("../admin","x","$id/withdraw","%2f")) {
            assertThrows(IllegalArgumentException::class.java){ModerationNotices.path(invalid,"appeal")}
        }
        assertThrows(IllegalArgumentException::class.java){ModerationNotices.path(id,"delete")}
        assertThrows(IllegalArgumentException::class.java){ModerationNotices.appealBody("other"," ")}
        assertThrows(IllegalArgumentException::class.java){ModerationNotices.appealBody("other","a".repeat(1001))}
        assertThrows(IllegalArgumentException::class.java){ModerationNotices.appealBody("admin","a")}
        assertEquals("explanation",ModerationNotices.appealBody("context"," explanation ").getString("statement"))
        assertEquals(setOf("reason","statement"),ModerationNotices.appealBody("context","text").keys().asSequence().toSet())
        assertThrows(IllegalArgumentException::class.java){ModerationNotices.withdrawBody(0)}
    }
}
