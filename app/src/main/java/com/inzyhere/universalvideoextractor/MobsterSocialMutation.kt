package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import java.util.UUID

/** Only explicit, authenticated server receipt routes may be persisted.
 * No local media grants, GIF delivery URLs, report/block actions or toggles.
 */
internal object MobsterSocialMutation {
    private fun uuid(value: Any?): String? = (value as? String)?.takeIf {
        runCatching { UUID.fromString(it).toString() == it }.getOrDefault(false)
    }
    private fun keys(body: JSONObject) = body.keys().asSequence().toSet()

    fun safePayload(route: String, body: JSONObject): JSONObject? {
        val fields = keys(body)
        val out = JSONObject()
        fun id(name: String): Boolean {
            val value = uuid(body.opt(name)) ?: return false
            out.put(name,value)
            return true
        }
        fun bool(name: String): Boolean {
            val value = body.opt(name) as? Boolean ?: return false
            out.put(name,value)
            return true
        }
        when (route) {
            "/me/follow" -> {
                if (fields != setOf("targetId","following") || !id("targetId") || !bool("following")) return null
            }
            "/community/likes" -> {
                if (!id("postId")) return null
                when (fields) {
                    setOf("postId","liked") -> if (!bool("liked")) return null
                    setOf("postId","notInterested") -> if (!bool("notInterested")) return null
                    setOf("postId","reaction") -> {
                        val reaction = body.opt("reaction") as? String ?: return null
                        if (reaction !in setOf("like","dislike","none")) return null
                        out.put("reaction",reaction)
                    }
                    else -> return null
                }
            }
            "/community/comments" -> {
                val action = body.opt("action") as? String ?: return null
                out.put("action",action)
                when(action) {
                    "create" -> {
                        if (fields - setOf("parentId","replyToId") != setOf("action","postId","commentId","body") ||
                            !id("postId") || !id("commentId")) return null
                        val text = (body.opt("body") as? String)?.trim() ?: return null
                        if (text.isEmpty() || text.length > 2000 || text.any { it == '\u0000' }) return null
                        // Signed URLs and tokens are not necessary for a durable text-only mutation.
                        // Leave text containing a URL in the ordinary online path.
                        if (Regex("(?i)https?://|content://|file://").containsMatchIn(text)) return null
                        out.put("body",text)
                        if ("parentId" in fields && !id("parentId")) return null
                        if ("replyToId" in fields && ("parentId" !in fields || !id("replyToId"))) return null
                    }
                    "like" -> if (fields != setOf("action","postId","commentId","liked") ||
                        !id("postId") || !id("commentId") || !bool("liked")) return null
                    "remove" -> if (fields != setOf("action","commentId") || !id("commentId")) return null
                    else -> return null
                }
            }
            else -> return null
        }
        return out
    }

    private fun validFollowReceipt(body: JSONObject, result: JSONObject): Boolean {
        if (uuid(body.opt("targetId")) == null || result.opt("targetId") != body.opt("targetId")) return false
        val desired = body.opt("following") as? Boolean ?: return false
        val following = result.opt("following") as? Boolean ?: return false
        val requested = result.opt("relationshipState") == "requested"
        if (result.has("relationshipState") && !requested) return false
        if (requested && following) return false
        // A private follow is accepted as a request, not an approved edge.
        // A server-confirmed replay reports the current pair, which may have
        // changed on another device since the idempotent write committed.
        if (result.has("receiptReplayed")) {
            return result.opt("receiptReplayed") == true && !result.has("followerCount")
        }
        if (requested && result.has("followerCount")) return false
        return desired == (following || requested)
    }

    fun validReceipt(route: String, body: JSONObject, result: JSONObject): Boolean = when(route) {
        "/me/follow" -> validFollowReceipt(body,result)
        "/community/likes" -> result.opt("postId") == body.opt("postId") && when {
            body.has("notInterested") -> result.opt("notInterested") == body.opt("notInterested")
            body.has("liked") -> result.opt("liked") == body.opt("liked") && result.optLong("likeCount",-1)>=0
            else -> {
                val reaction=body.optString("reaction")
                result.opt("liked")== (reaction=="like") && result.opt("disliked")== (reaction=="dislike") &&
                    result.optLong("likeCount",-1)>=0
            }
        }
        "/community/comments" -> when(body.optString("action")) {
            "create" -> result.opt("commentId")==body.opt("commentId") && result.optString("state") in setOf("pending","approved")
            "like" -> result.opt("commentId")==body.opt("commentId") && result.opt("liked")==body.opt("liked") &&
                result.optLong("likeCount",-1)>=0
            "remove" -> result.opt("accepted")==true
            else -> false
        }
        else -> false
    }
}
