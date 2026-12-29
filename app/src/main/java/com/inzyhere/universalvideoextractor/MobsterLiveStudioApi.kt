package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import java.time.Instant
import java.time.Duration
import java.time.LocalDateTime
import java.time.ZoneId
import java.util.UUID
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive

internal object MobsterLiveStudioApi {
    data class Video(val id: String,val title: String)
    data class Room(val id: String,val contentId: String,val title: String,val start: Instant,
                    val end: Instant,val state: String,val heartbeat: Instant?,val ephemeral:Boolean=false)
    data class Dashboard(val rooms: List<Room>,val videos: List<Video>,val truncated: Boolean,val cameraCreationAvailable:Boolean=false)
    data class Schedule(val id: String,val contentId: String,val start: Instant,val end: Instant)
    class PublishGrant(val roomId: String,val token: String,val expiry: Instant) {
        override fun toString() = "PublishGrant(redacted)"
    }
    internal fun scheduleTime(value: String, minutes: Int, zone: ZoneId, now: Instant): Pair<Instant,Instant> {
        require(minutes in 1..1440)
        val local = LocalDateTime.parse(value.trim())
        val offsets = zone.rules.getValidOffsets(local)
        require(offsets.size == 1) { "Choose an unambiguous local time" }
        val start = local.toInstant(offsets.single())
        require(start.isAfter(now) && !start.isAfter(now.plus(Duration.ofDays(7))))
        return start to start.plusSeconds(minutes.toLong()*60)
    }
    private fun id(value: String): String = value.also { require(UUID.fromString(it).toString() == it) }
    private suspend fun request(owner: String,method: String,path: String,body: JSONObject? = null): JSONObject {
        check(MobsterSession.accountId.value == owner)
        val result = MobsterSession.authenticated(method,path,body,expectedId=owner)
        currentCoroutineContext().ensureActive()
        check(MobsterSession.accountId.value == owner)
        return result
    }
    private fun room(row: JSONObject): Room {
        val start = Instant.parse(row.getString("scheduledStart"))
        val end = Instant.parse(row.getString("scheduledEnd"))
        val state = row.getString("roomState")
        require(end.isAfter(start) && Duration.between(start,end) <= Duration.ofHours(24))
        require(state in setOf("scheduled","broadcasting","ended","cancelled"))
        return Room(id(row.getString("roomId")),id(row.getString("contentId")),row.optString("title").take(300),
            start,end,state,if (row.isNull("heartbeatAt")) null else Instant.parse(row.getString("heartbeatAt")),row.optBoolean("ephemeral",false))
    }
    suspend fun dashboard(owner: String): Dashboard {
        val result = request(owner,"GET","/live/rooms")
        val rooms = result.getJSONArray("rooms")
        val videos = result.getJSONArray("eligibleVideos")
        require(rooms.length() <= 100 && videos.length() <= 100)
        return Dashboard((0 until rooms.length()).map { room(rooms.getJSONObject(it)) }.distinctBy { it.id },
            (0 until videos.length()).map {
                val row = videos.getJSONObject(it)
                Video(id(row.getString("contentId")),row.getString("title").take(300))
            }.distinctBy { it.id },result.getBoolean("roomsTruncated") || result.getBoolean("videosTruncated"),result.optBoolean("cameraCreationAvailable",false))
    }
    suspend fun schedule(owner: String,draft: Schedule): Room {
        val result = room(request(owner,"POST","/live/rooms",JSONObject()
            .put("roomId",id(draft.id)).put("contentId",id(draft.contentId))
            .put("scheduledStart",draft.start.toString()).put("scheduledEnd",draft.end.toString())))
        require(result.id == draft.id && result.contentId == draft.contentId &&
            result.start == draft.start && result.end == draft.end)
        return result
    }
    suspend fun createCameraRoom(owner:String,title:String,audience:String="signed_in"):Room {
        require(title.trim().length in 1..300 && audience in setOf("signed_in","followers"))
        val result=room(request(owner,"POST","/live/rooms",JSONObject().put("mode","ephemeral_camera")
            .put("title",title.trim()).put("rightsConfirmed",true).put("audience",audience)))
        require(result.ephemeral && result.state in setOf("scheduled","broadcasting") && result.end.isAfter(Instant.now()))
        return result
    }
    suspend fun action(owner: String,room: String,action: String) {
        require(action in setOf("cancel","end","finish"))
        val result = room(request(owner,"POST","/live/rooms/${id(room)}/$action",JSONObject()))
        require(result.id == room && when(action) {
            "cancel" -> result.state=="cancelled"
            "end" -> result.state=="ended"
            else -> result.state in setOf("ended","cancelled")
        })
    }
    suspend fun issue(owner: String,room: String,nativeCamera:Boolean=false): PublishGrant {
        val body=JSONObject()
        if(nativeCamera) body.put("mode","native_camera")
        val result = request(owner,"POST","/live/rooms/${id(room)}/grants/publish/issue",body)
        if(nativeCamera) require(result.optString("publisherPolicy") ==
            if(BuildConfig.MOBSTER_LIVE_WSS_ORIGIN.isNotBlank()) "native_wss_pilot" else "native_rtmps_pilot")
        require(result.getString("roomId") == room && result.getString("purpose") == "publish")
        val token = result.getString("grant")
        val expiry = Instant.parse(result.getString("expiresAt"))
        require(MobsterNativeLiveApi.opaque(token,43,43) && expiry.isAfter(Instant.now()))
        return PublishGrant(room,token,expiry)
    }
    suspend fun revoke(owner: String,room: String) {
        require(request(owner,"POST","/live/rooms/${id(room)}/grants/publish/revoke",JSONObject()).getBoolean("revoked"))
    }
    suspend fun revokeSession(owner: String, grant: PublishGrant): Boolean {
        val result=request(owner,"POST","/live/rooms/${id(grant.roomId)}/grants/publish/revoke",
            JSONObject().put("grant",grant.token))
        require(result.getBoolean("revoked"))
        return result.getBoolean("matched")
    }
}
