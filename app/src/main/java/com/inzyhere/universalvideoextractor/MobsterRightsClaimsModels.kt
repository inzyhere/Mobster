package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import java.time.LocalDate
import java.time.OffsetDateTime
import java.util.UUID

internal data class RightsClaimReference(val id:String,val contentId:String,val revision:Long,val territory:String,
    val validUntil:String,val basis:String)
internal data class RightsClaimCandidate(val id:String,val mediaType:String,val title:String,val createdAt:String)
internal data class OwnRightsClaim(val id:String,val referenceId:String,val candidateId:String,val revision:Long,
    val referenceRevision:Long,val state:String,val territory:String,val basis:String,val createdAt:String,val expiresAt:String,
    val reviewState:String="pending",val reviewReason:String?=null)
internal data class RightsClaimPage<T>(val items:List<T>,val next:String?)
internal object RightsClaimModels {
    fun id(value:String):String=value.also {require(UUID.fromString(it).toString()==it)}
    private fun revision(obj:JSONObject,key:String):Long {
        val raw=obj.get(key);require(raw is Int||raw is Long)
        return (raw as Number).toLong().also{require(it>0)}
    }
    private fun territory(raw:String)=raw.also{require(it.matches(Regex("WORLD|[A-Z]{2}")))}
    private fun basis(raw:String)=raw.also{require(it in setOf("owns","authorized","licensed","permission"))}
    private fun <T> page(obj:JSONObject,map:(JSONObject)->T):RightsClaimPage<T>{
        val array=obj.getJSONArray("items");require(array.length()<=25)
        val next=if(obj.isNull("nextCursor"))null else id(obj.getString("nextCursor"))
        return RightsClaimPage((0 until array.length()).map{map(array.getJSONObject(it))},next)
    }
    fun references(obj:JSONObject)=page(obj){r->RightsClaimReference(id(r.getString("referenceId")),id(r.getString("contentId")),
        revision(r,"revision"),territory(r.getString("territory")),LocalDate.parse(r.getString("validUntil")).toString(),basis(r.getString("rightsBasis")))}
    fun candidates(obj:JSONObject,ref:RightsClaimReference):RightsClaimPage<RightsClaimCandidate>{
        require(obj.getString("referenceId")==ref.id&&revision(obj,"referenceRevision")==ref.revision)
        return page(obj){r->
            require(r.getString("status")=="candidate_only")
            RightsClaimCandidate(id(r.getString("contentId")),r.getString("mediaType").also{require(it in setOf("image","audio","video"))},
                r.getString("title").also{require(it.codePointCount(0,it.length)<=160)},
                OffsetDateTime.parse(r.getString("createdAt")).toString())
        }
    }
    fun claim(obj:JSONObject):OwnRightsClaim{
        require(obj.getString("status")=="claim_only")
        val state=obj.getString("state").also{require(it in setOf("submitted","withdrawn"))}
        val reviewState=obj.optString("reviewState",if(state=="withdrawn")"withdrawn" else "pending")
        val reviewReason=if(obj.isNull("reviewReason"))null else obj.getString("reviewReason")
        val reasons=mapOf("needs_documentation" to setOf("document_digest_only","ownership_scope_unverified","license_scope_unverified"),
            "reviewed_no_action" to setOf("insufficient_evidence","possible_authorized_use","no_action_needed"),
            "refer_to_policy_review" to setOf("human_policy_review_required"))
        require(if(state=="withdrawn")reviewState=="withdrawn"&&reviewReason==null
            else if(reviewState=="pending")reviewReason==null else reviewReason in reasons[reviewState].orEmpty())
        return OwnRightsClaim(id(obj.getString("claimId")),id(obj.getString("referenceId")),id(obj.getString("candidateId")),
            revision(obj,"revision"),revision(obj,"referenceRevision"),state,territory(obj.getString("territory")),basis(obj.getString("rightsBasis")),
            OffsetDateTime.parse(obj.getString("createdAt")).toString(),OffsetDateTime.parse(obj.getString("expiresAt")).toString(),reviewState,reviewReason)
    }
    fun claims(obj:JSONObject)=page(obj,::claim)
    fun submission(ref:RightsClaimReference,candidate:RightsClaimCandidate,statement:String,evidence:String,attested:Boolean):JSONObject{
        val value=statement.trim();require(value.codePointCount(0,value.length) in 1..1000&&value.none{it.code<32&&it!='\n'&&it!='\t'})
        require(ref.revision>0&&attested&&evidence.matches(Regex("[a-f0-9]{64}")))
        return JSONObject().put("referenceId",id(ref.id)).put("candidateId",id(candidate.id)).put("expectedReferenceRevision",ref.revision)
            .put("statement",value).put("evidenceSha256",evidence).put("attested",true)
    }
}
