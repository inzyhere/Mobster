package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import java.net.URI

/** Navigate with stable creator identity rather than a display name or guessed account. */
internal sealed interface MobsterPlayerCreatorRoute {
    data class Native(val id: String): MobsterPlayerCreatorRoute
    data class External(val url: String): MobsterPlayerCreatorRoute

    companion object {
        fun resolve(platform: String, channelId: String, channelUrl: String,
                    nativeReference: Boolean): MobsterPlayerCreatorRoute? {
            if (nativeReference || platform.equals("Mobster", true)) {
                return mobsterProfileId(channelId)?.let(::Native)
            }
            val supplied = runCatching { URI(channelUrl.trim()) }.getOrNull()
            if (supplied != null && supplied.scheme.equals("https", true) &&
                !supplied.host.isNullOrBlank() && supplied.userInfo == null &&
                supplied.port in setOf(-1, 443) && supplied.rawFragment == null) {
                return External(supplied.toASCIIString())
            }
            if (platform.contains("youtube", true) && channelId.matches(Regex("UC[A-Za-z0-9_-]{22}"))) {
                return External("https://www.youtube.com/channel/$channelId")
            }
            return null
        }
    }

    fun open(context: Context) {
        when (this) {
            is Native -> {
                val owner = MobsterSession.accountId.value
                if (owner != null) openMobsterPublicProfile(context, owner, id)
                else Toast.makeText(context, "Sign in to view this creator.", Toast.LENGTH_SHORT).show()
            }
            is External -> runCatching {
                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
            }.onFailure { Toast.makeText(context, "Could not open creator.", Toast.LENGTH_SHORT).show() }
        }
    }
}
