package com.inzyhere.universalvideoextractor

import android.app.ActivityManager
import android.content.Context
import android.media.MediaCodecList
import android.media.MediaFormat
import android.net.ConnectivityManager
import android.net.NetworkCapabilities

internal object ShortsPoolPolicy {
    fun progressiveMp4(url: String, declared: String): Boolean {
        val uri = runCatching { java.net.URI(url) }.getOrNull() ?: return false
        if (uri.scheme != "https" || uri.host.isNullOrBlank() || uri.rawUserInfo != null) return false
        val mime = declared.substringBefore(';').trim().lowercase(java.util.Locale.ROOT)
        val path = uri.path.orEmpty().lowercase(java.util.Locale.ROOT)
        if (path.endsWith(".m3u8") || path.endsWith(".mpd") || mime.contains("mpegurl") ||
            mime.contains("dash+xml") || mime.startsWith("audio/")) return false
        return mime == "video/mp4" || (mime.isBlank() || mime == "application/octet-stream") && path.endsWith(".mp4")
    }

    fun allow(memoryClassMb: Int, availableMb: Long, lowMemory: Boolean,
              unmetered: Boolean, fastNetwork: Boolean, decoderInstances: Int): Boolean =
        memoryClassMb >= 256 && availableMb >= 512 && !lowMemory &&
            unmetered && fastNetwork && decoderInstances >= 2

    fun decoderInstances(): Int = runCatching {
        MediaCodecList(MediaCodecList.REGULAR_CODECS).codecInfos
            .filter { !it.isEncoder && it.supportedTypes.any { type -> type.equals(MediaFormat.MIMETYPE_VIDEO_AVC, true) } }
            .maxOfOrNull { info ->
                runCatching { info.getCapabilitiesForType(MediaFormat.MIMETYPE_VIDEO_AVC).maxSupportedInstances }
                    .getOrDefault(0)
            } ?: 0
    }.getOrDefault(0)

    fun eligible(context: Context, fastNetwork: Boolean, decoderInstances: Int): Boolean = runCatching {
        val memory = context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        val info = ActivityManager.MemoryInfo().also { memory.getMemoryInfo(it) }
        val network = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val caps = network.activeNetwork?.let(network::getNetworkCapabilities)
        val unmetered = caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED) &&
            caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) &&
            network.restrictBackgroundStatus != ConnectivityManager.RESTRICT_BACKGROUND_STATUS_ENABLED
        allow(memory.memoryClass, info.availMem / (1024L * 1024L), info.lowMemory || memory.isLowRamDevice,
            unmetered, fastNetwork, decoderInstances)
    }.getOrDefault(false)
}
