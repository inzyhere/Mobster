package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import java.util.UUID

/** Recipient-only data. Never written to the shared notification disk cache. */
internal data class ModerationAppeal(
    val id: String, val state: String, val revision: Long,
    val resolutionAction: String?, val resolutionReason: String?, val resolutionEffect: String?
) {
    val canWithdraw get() = state in setOf("submitted", "under_review") && resolutionAction == null
}

internal data class ModerationNotice(
    val id: String, val subjectKind: String, val subjectId: String, val action: String, val policy: String,
    val effect: String, val createdAt: String, val read: Boolean,
    val appealEligible: Boolean, val appeal: ModerationAppeal?
) {
    val canAppeal get() = appealEligible && appeal == null && action == "hold" && effect == "held"
}

internal data class ModerationNoticePage(val items: List<ModerationNotice>, val cursor: String?)

internal object ModerationNotices {
    private val uuidPattern=Regex("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
    private fun id(value: String):String {
        require(uuidPattern.matches(value) && UUID.fromString(value).toString()==value)
        return value
    }
    fun path(notice: String, action: String): String {
        require(action in setOf("read","appeal","withdraw"))
        return "/me/moderation/notices/${id(notice)}/$action"
    }
    private fun JSONObject.optionalText(key: String): String? =
        optString(key).takeIf { !isNull(key) && it.isNotBlank() && it!="null" }
    fun page(data: JSONObject):ModerationNoticePage {
        val rows=data.getJSONArray("items")
        require(rows.length()<=50)
        val items=List(rows.length()) { i ->
            val row=rows.getJSONObject(i)
            val noticeId=id(row.getString("noticeId"))
            val kind=row.getString("subjectKind").also { require(it in setOf("content","comment")) }
            val action=row.getString("action").also { require(it in setOf("hold","release")) }
            val effect=row.getString("effect").also { require(it in setOf("held","restored","released_not_restored")) }
            val policy=row.getString("policyCode").also { require(it in setOf("spam","harassment","sexual_content","violence","rights","other")) }
            val state=row.optJSONObject("appeal")?.let { a ->
                val revision=a.getLong("revision").also { require(it>0) }
                val status=a.getString("state").also { require(it in setOf("submitted","under_review","upheld","overturned","withdrawn")) }
                val result=a.optJSONObject("resolution")
                ModerationAppeal(id(a.getString("appealId")),status,revision,
                    result?.optionalText("action"),result?.optionalText("reasonCode"),result?.optionalText("effect"))
            }
            ModerationNotice(noticeId,kind,id(row.getString("subjectId")),action,policy,effect,row.getString("createdAt"),
                row.getBoolean("read"),row.optBoolean("appealEligible",false),state)
        }
        require(items.map { it.id }.distinct().size==items.size)
        val cursor=data.optionalText("nextCursor")?.also { require(it.matches(Regex("[A-Za-z0-9_-]{10,160}"))) }
        return ModerationNoticePage(items,cursor)
    }
    fun appealBody(reason: String, statement: String):JSONObject {
        require(reason in setOf("mistake","context","rights","other"))
        require(statement.trim().isNotEmpty() && statement.trim().length<=1000)
        return JSONObject().put("reason",reason).put("statement",statement.trim())
    }
    fun withdrawBody(revision: Long):JSONObject {
        require(revision in 1 until Long.MAX_VALUE)
        return JSONObject().put("expectedRevision",revision)
    }
}
