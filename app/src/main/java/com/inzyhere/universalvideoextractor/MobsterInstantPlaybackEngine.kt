package com.inzyhere.universalvideoextractor

import android.app.ActivityManager
import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
import androidx.media3.common.MimeTypes

/**
 * Device/network-aware policy shared by Mobster's feed players.
 *
 * This is a client-side playback coordinator, not a CDN or extractor. It
 * budgets preloading and startup buffers according to the current device.
 */
internal object MobsterInstantPlaybackEngine {
    data class Tuning(
        val preloadDepth: Int,
        val nextPreloadMs: Long,
        val secondPreloadMs: Long,
        val minBufferMs: Int,
        val maxBufferMs: Int,
        val playbackBufferMs: Int,
        val rebufferMs: Int,
        val fastNetwork: Boolean
    )

    fun tuning(context: Context): Tuning {
        val app = context.applicationContext
        val memoryClass = runCatching {
            (app.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).memoryClass
        }.getOrDefault(192)
        val capabilities = runCatching {
            val manager = app.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            manager.activeNetwork?.let(manager::getNetworkCapabilities)
        }.getOrNull()
        val downstreamKbps = capabilities?.linkDownstreamBandwidthKbps ?: 0
        val unmetered = capabilities?.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED) == true
        val connected = capabilities?.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) == true
        val fastNetwork = connected && (unmetered || downstreamKbps >= 8_000)
        // Two ahead is deliberately reserved for devices with enough memory and
        // a fast/unmetered connection. Everyone else prepares only the next item.
        val depth = if (memoryClass >= 256 && fastNetwork) 2 else 1
        return if (depth == 2) {
            Tuning(
                preloadDepth = 2,
                nextPreloadMs = 3_000L,
                secondPreloadMs = 1_000L,
                minBufferMs = 2_500,
                maxBufferMs = 18_000,
                playbackBufferMs = 350,
                rebufferMs = 900,
                fastNetwork = true
            )
        } else {
            Tuning(
                preloadDepth = 1,
                nextPreloadMs = 2_000L,
                secondPreloadMs = 0L,
                minBufferMs = 3_500,
                maxBufferMs = 20_000,
                playbackBufferMs = 500,
                rebufferMs = 1_200,
                fastNetwork = false
            )
        }
    }

    /** Explicit MIME hints keep HLS/DASH adaptive manifests recognizable even
     * when a provider appends signed query parameters to the manifest URL. */
    fun inferMimeType(rawUrl: String): String? {
        val path = runCatching { Uri.parse(rawUrl).lastPathSegment.orEmpty() }
            .getOrDefault(rawUrl.substringBefore('?').substringAfterLast('/'))
            .lowercase()
        return when {
            path.endsWith(".m3u8") -> MimeTypes.APPLICATION_M3U8
            path.endsWith(".mpd") -> MimeTypes.APPLICATION_MPD
            else -> null
        }
    }
}
