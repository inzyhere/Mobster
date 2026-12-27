package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.net.Uri
import org.json.JSONObject

/** One presentation/route contract for the inbox and authenticated OS alerts. */
internal data class MobsterActivityNotice(
    val id: String, val actorId: String, val name: String, val username: String,
    val kind: String, val postId: String?, val commentId: String?, val roomId: String?,
    val avatarId: String?, val read: Boolean, val liveRoom: MobsterNativeLiveApi.Room?,
    val externalDiscussion: Boolean = false, val contentTitle: String = "", val commentPreview: String = ""
) {
    val action: String get() = when(kind) {
        "new_follower" -> "followed you."
        "creator_publication" -> "published something new."
        "creator_live" -> "is live."
        "post_share" -> "shared your post."
        "shared_with_you" -> "shared a post with you."
        "post_like" -> "liked your post."
        "comment_like" -> "liked your comment."
        "post_comment" -> "commented on your post."
        "comment_reply" -> "replied to your comment."
        "comment_mention", "post_mention" -> "mentioned you."
        else -> "sent you an activity update."
    }
    val title: String get() = "$name $action"
    val contextLine: String get() = commentPreview.ifBlank { contentTitle }.trim().take(200)
    val handle: String get() = username.takeIf { it.isNotBlank() }?.let { "@$it" }.orEmpty()
    val opensComments: Boolean get() = kind in setOf("comment_like", "post_comment", "comment_reply", "comment_mention")

    val openLabel: String get() = when {
        liveRoom != null || kind == "creator_live" -> "Watch live"
        opensComments -> "View comments"
        postId != null -> "View post"
        else -> "View profile"
    }

    fun open(context: Context, owner: String, onExternalDiscussion: (String, String?) -> Unit,
             onLive: (MobsterNativeLiveApi.Room)->Unit) {
        if (MobsterSession.accountId.value != owner) return
        if (liveRoom != null) { onLive(liveRoom); return }
        if (postId != null && externalDiscussion && opensComments) {
            onExternalDiscussion(postId, commentId)
            return
        }
        if (postId != null) {
            context.startActivity(Intent(context, SharedPostActivity::class.java)
                .setData(Uri.parse("mobster://post/$postId"))
                .putExtra("notice_owner",owner)
                .putExtra("notice_comments",opensComments)
                .putExtra("notice_comment_id",commentId))
        } else {
            openMobsterPublicProfile(context,owner,actorId)
        }
    }
    companion object {
        fun parse(row: JSONObject): MobsterActivityNotice? {
            fun id(key: String) = mobsterProfileId(row.optString(key))
            return MobsterActivityNotice(id("id") ?: return null, id("actorId") ?: return null,
                row.optString("actorName").trim().take(160).ifBlank { "Mobster member" },
                row.optString("actorUsername").trim().take(32), row.optString("kind"),
                id("postId"),id("commentId"),id("roomId"),id("avatarAssetId"),row.optBoolean("read"),
                row.optJSONObject("room")?.let { MobsterNativeLiveApi.parse(it,android.os.SystemClock.elapsedRealtime()) },
                row.optBoolean("externalDiscussion"), row.optString("contentTitle").take(160),
                row.optString("commentPreview").take(200))
        }
        suspend fun get(owner: String, id: String): MobsterActivityNotice? =
            MobsterSession.authenticated("GET","/me/notifications?id="+Uri.encode(id),expectedId=owner)
                .optJSONObject("item")?.let(::parse)?.takeIf { it.id == id }
    }
}
