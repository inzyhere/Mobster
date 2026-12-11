package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities

internal object MobsterAudioWarmupPolicy {
    const val MAX_AGE_MS = 20_000L
    const val PRELOAD_MS = 2_000L

    fun eligible(remainingMs: Long, bufferedAheadMs: Long, playing: Boolean,
                 shuffle: Boolean, repeatMode: Int, networkAllowed: Boolean): Boolean =
        playing && !shuffle && repeatMode != 1 && networkAllowed &&
            remainingMs in 4_000L..18_000L && bufferedAheadMs >= minOf(5_000L, remainingMs)

    fun networkAllowed(context: Context): Boolean = runCatching {
        val manager = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val caps = manager.activeNetwork?.let(manager::getNetworkCapabilities)
        caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) &&
            caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED) &&
            manager.restrictBackgroundStatus != ConnectivityManager.RESTRICT_BACKGROUND_STATUS_ENABLED
    }.getOrDefault(false)
}
