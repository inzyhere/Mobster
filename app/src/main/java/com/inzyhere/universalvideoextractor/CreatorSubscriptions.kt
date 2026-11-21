package com.inzyhere.universalvideoextractor

import android.content.Context
import org.json.JSONObject

/**
 * Local creator subscriptions, following the NewPipe model.
 * These subscriptions work across supported sources without pretending to
 * mutate a remote account. YouTube account actions are handled separately.
 */
object CreatorSubscriptions {
    private const val PREFS = "mobster_creator_subscriptions"
    private const val KEY = "subscriptions"

    private fun store(context: Context): JSONObject = runCatching {
        JSONObject(context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY, "{}") ?: "{}")
    }.getOrElse { JSONObject() }

    fun key(platform: String, creatorUrl: String, channelHandle: String, creatorName: String): String {
        val identity = creatorUrl.trim().ifBlank { channelHandle.trim() }.ifBlank { creatorName.trim() }
        if (identity.isBlank()) return ""
        return platform.trim().lowercase() + "|" + identity.lowercase()
    }

    fun isFollowing(context: Context, creatorKey: String): Boolean =
        creatorKey.isNotBlank() && store(context).optBoolean(creatorKey, false)

    fun setFollowing(context: Context, creatorKey: String, following: Boolean) {
        if (creatorKey.isBlank()) return
        val values = store(context)
        if (following) values.put(creatorKey, true) else values.remove(creatorKey)
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString(KEY, values.toString()).apply()
    }

    fun toggle(context: Context, creatorKey: String): Boolean {
        val following = !isFollowing(context, creatorKey)
        setFollowing(context, creatorKey, following)
        return following
    }
}
