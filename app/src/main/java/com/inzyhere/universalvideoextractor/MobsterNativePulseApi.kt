package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import java.util.UUID

/** Native account transport; the final shared realtime gateway replaces snapshot polling. */
internal class MobsterNativePulseApi(
    private val owner: String,
    private val streamId: String,
    private val provider: String,
    private val providerStreamId: String,
    private val nativeRoomId: String?
) {
    data class Snapshot(val moments: List<MobsterPulseMoment>, val joined: Set<String>,
                        val paused: Boolean, val canManage: Boolean)
    private val base = if (nativeRoomId != null)
        "/live/rooms/${UUID.fromString(nativeRoomId)}/pulse"
        else "/live/external/$streamId/pulse"

    private suspend fun call(action: String, fields: JSONObject = JSONObject()): JSONObject {
        check(MobsterSession.accountId.value == owner)
        return if (nativeRoomId != null) {
            if (action == "snapshot") MobsterSession.authenticated("GET",base,expectedId=owner)
            else MobsterSession.authenticated("POST",base+if (action=="create") "" else "/$action",
                fields,expectedId=owner)
        } else {
            val payload=JSONObject(fields.toString()).put("provider",provider)
                .put("providerStreamId",providerStreamId)
            MobsterSession.authenticated("POST","$base/$action",payload,expectedId=owner)
        }.also { check(MobsterSession.accountId.value == owner) }
    }

    suspend fun snapshot(): Snapshot {
        return decode(call("snapshot"))
    }

    fun decode(data: JSONObject): Snapshot {
        check(data.optString(if (nativeRoomId!=null) "roomId" else "streamId") ==
            (nativeRoomId ?: streamId))
        val rows=data.getJSONArray("items")
        val moments=mutableListOf<MobsterPulseMoment>()
        val joined=mutableSetOf<String>()
        for (i in 0 until minOf(rows.length(),8)) {
            val row=rows.getJSONObject(i)
            val id=UUID.fromString(row.getString("momentId")).toString()
            val count=row.optInt("participantCount").coerceAtLeast(0)
            val visible=row.optBoolean("audienceVisible") && count>=5
            val raw=row.optJSONObject("expressionCounts")
            val counts=if (visible && raw!=null) raw.keys().asSequence().associateWith {
                raw.optInt(it).coerceIn(0,count)
            }.filterKeys { it in setOf("excited","amused","surprised","curious","confused",
                "appreciative","disagreeing","frustrated") } else emptyMap()
            if (row.optBoolean("joined")) joined.add(id)
            moments.add(MobsterPulseMoment(id,streamId,counts,if (visible) count else 0,
                row.optString("expiresAt").takeIf { it.isNotBlank() && !row.isNull("expiresAt") },visible))
        }
        return Snapshot(moments,joined,data.optBoolean("paused"),data.optBoolean("canManage"))
    }

    suspend fun create(id: String, expression: String): String =
        call("create",JSONObject().put("momentId",id).put("expression",expression)).getString("momentId")

    suspend fun join(id: String, expression: String) {
        call("${UUID.fromString(id)}/join",JSONObject().put("expression",expression))
    }

    suspend fun leave(id: String) { call("${UUID.fromString(id)}/leave") }

    suspend fun pause(paused: Boolean) {
        check(nativeRoomId!=null)
        call("pause",JSONObject().put("paused",paused))
    }
}
