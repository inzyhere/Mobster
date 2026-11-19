package com.inzyhere.universalvideoextractor

import android.net.Uri

/**
 * Maps the foreground app and visible media URL to an extraction profile.
 *
 * This is routing metadata only. It does not inspect another app's private
 * player state, cookies, storage, or encrypted network traffic.
 */
internal object PlatformSourceRegistry {
    data class Profile(
        val key: String,
        val label: String,
        val kind: Kind
    )

    enum class Kind { SOCIAL_APP, CHROMIUM_BROWSER, OTHER_BROWSER, UNKNOWN }

    private val chromiumBrowsers = mapOf(
        "com.android.chrome" to "Chrome",
        "com.sec.android.app.sbrowser" to "Samsung Internet",
        "com.brave.browser" to "Brave",
        "com.microsoft.emmx" to "Microsoft Edge",
        "com.opera.browser" to "Opera",
        "com.opera.mini.native" to "Opera Mini",
        "com.vivaldi.browser" to "Vivaldi",
        "com.kiwibrowser.browser" to "Kiwi Browser",
        "com.yandex.browser" to "Yandex Browser",
        "org.cromite.cromite" to "Cromite",
        "com.ecosia.android" to "Ecosia",
        "com.duckduckgo.mobile.android" to "DuckDuckGo",
        "com.UCMobile.intl" to "UC Browser",
        "com.transsion.phoenix" to "Phoenix Browser",
        "mark.via.gp" to "Via Browser",
        "org.adblockplus.browser" to "ABP Browser",
        "com.aloha.browser" to "Aloha Browser"
    )

    private val otherBrowsers = mapOf(
        "org.mozilla.firefox" to "Firefox",
        "org.mozilla.firefox_beta" to "Firefox Beta",
        "org.mozilla.fenix" to "Firefox Focus"
    )

    private val socialApps = mapOf(
        "com.google.android.youtube" to "YouTube",
        "com.instagram.android" to "Instagram",
        "com.facebook.katana" to "Facebook",
        "com.facebook.lite" to "Facebook Lite",
        "com.snapchat.android" to "Snapchat",
        "com.whatsapp" to "WhatsApp",
        "com.whatsapp.w4b" to "WhatsApp Business",
        "com.zhiliaoapp.musically" to "TikTok",
        "com.ss.android.ugc.trill" to "TikTok",
        "com.twitter.android" to "X",
        "com.reddit.frontpage" to "Reddit",
        "com.pinterest" to "Pinterest",
        "tv.twitch.android.app" to "Twitch",
        "org.telegram.messenger" to "Telegram",
        "com.linkedin.android" to "LinkedIn"
    )

    fun forPackage(packageName: String): Profile = when {
        socialApps.containsKey(packageName) ->
            Profile(packageName, socialApps.getValue(packageName), Kind.SOCIAL_APP)
        chromiumBrowsers.containsKey(packageName) ->
            Profile(packageName, chromiumBrowsers.getValue(packageName), Kind.CHROMIUM_BROWSER)
        otherBrowsers.containsKey(packageName) ->
            Profile(packageName, otherBrowsers.getValue(packageName), Kind.OTHER_BROWSER)
        else -> Profile(packageName, packageName.substringAfterLast('.'), Kind.UNKNOWN)
    }

    fun forUrl(value: String): Profile {
        val uri = runCatching { Uri.parse(value) }.getOrNull() ?: return Profile("generic", "Web media", Kind.UNKNOWN)
        val host = uri.host.orEmpty().lowercase().removePrefix("www.")
        val path = uri.path.orEmpty().lowercase()
        return when {
            host == "youtube.com" || host.endsWith(".youtube.com") || host == "youtu.be" ->
                if (path.startsWith("/shorts/")) Profile("youtube_shorts", "YouTube Shorts", Kind.SOCIAL_APP)
                else Profile("youtube", "YouTube", Kind.SOCIAL_APP)
            host == "instagram.com" || host.endsWith(".instagram.com") ->
                if (path.startsWith("/reel/")) Profile("instagram_reels", "Instagram Reels", Kind.SOCIAL_APP)
                else Profile("instagram", "Instagram", Kind.SOCIAL_APP)
            host == "facebook.com" || host.endsWith(".facebook.com") || host.endsWith(".fb.watch") ->
                if (path.contains("/reel")) Profile("facebook_reels", "Facebook Reels", Kind.SOCIAL_APP)
                else Profile("facebook_video", "Facebook Video", Kind.SOCIAL_APP)
            host == "tiktok.com" || host.endsWith(".tiktok.com") ->
                Profile("tiktok", "TikTok", Kind.SOCIAL_APP)
            host == "x.com" || host == "twitter.com" || host.endsWith(".x.com") ->
                Profile("x", "X", Kind.SOCIAL_APP)
            host == "reddit.com" || host.endsWith(".reddit.com") ->
                Profile("reddit", "Reddit", Kind.SOCIAL_APP)
            host == "vimeo.com" || host.endsWith(".vimeo.com") ->
                Profile("vimeo", "Vimeo", Kind.UNKNOWN)
            host == "twitch.tv" || host.endsWith(".twitch.tv") ->
                Profile("twitch", "Twitch", Kind.SOCIAL_APP)
            host == "dailymotion.com" || host.endsWith(".dailymotion.com") ->
                Profile("dailymotion", "Dailymotion", Kind.UNKNOWN)
            host == "snapchat.com" || host.endsWith(".snapchat.com") ->
                Profile("snapchat", "Snapchat", Kind.SOCIAL_APP)
            host == "whatsapp.com" || host.endsWith(".whatsapp.com") ->
                Profile("whatsapp", "WhatsApp", Kind.SOCIAL_APP)
            else -> Profile("generic", "Web media", Kind.UNKNOWN)
        }
    }

    fun isBrowser(profile: Profile): Boolean =
        profile.kind == Kind.CHROMIUM_BROWSER || profile.kind == Kind.OTHER_BROWSER

    fun hasMediaIntent(text: List<String>): Boolean {
        val cues = listOf("video", "playing", "play video", "shorts", "reel", "watch", "media", "stream")
        return text.any { value ->
            val normalized = value.lowercase()
            cues.any(normalized::contains)
        }
    }
}
