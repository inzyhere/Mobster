package com.inzyhere.universalvideoextractor

import android.app.ActivityManager
import android.content.Context
import android.media.MediaCodecList
import android.media.MediaFormat
import android.net.ConnectivityManager
import android.net.NetworkCapabilities

internal object ShortsPoolPolicy {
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
        val unmetered = caps?.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED) == true &&
            caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) &&
            network.restrictBackgroundStatus != ConnectivityManager.RESTRICT_BACKGROUND_STATUS_ENABLED
        allow(memory.memoryClass, info.availMem / (1024L * 1024L), info.lowMemory || memory.isLowRamDevice,
            unmetered, fastNetwork, decoderInstances)
    }.getOrDefault(false)
}
