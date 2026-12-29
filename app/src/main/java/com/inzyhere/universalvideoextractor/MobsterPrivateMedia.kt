package com.inzyhere.universalvideoextractor

import java.net.URI

/** Only the HTTPS Mobster API origin, never arbitrary media providers. */
internal object MobsterPrivateMedia {
    private val path = Regex("/v1/media/private-original/(catalogue_asset|social_post|profile_avatar)/[0-9a-f-]{36}/[0-9a-f-]{36}/(video|audio|image)")
    fun isGateway(raw: String): Boolean = runCatching {
        val base = URI(BuildConfig.MOBSTER_ACCOUNT_API_URL.trimEnd('/'))
        val uri = URI(raw)
        base.scheme == "https" && uri.scheme == "https" && base.host != null &&
            base.host.equals(uri.host, true) && base.port == uri.port &&
            uri.rawUserInfo == null && uri.rawFragment == null && uri.rawQuery == null &&
            path.matches(uri.rawPath.orEmpty())
    }.getOrDefault(false)
}
