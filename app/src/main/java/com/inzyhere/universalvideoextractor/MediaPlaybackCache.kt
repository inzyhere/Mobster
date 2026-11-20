package com.inzyhere.universalvideoextractor

import android.content.Context
import androidx.media3.datasource.CacheDataSource
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.database.StandaloneDatabaseProvider
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.upstream.CacheDataSource
import androidx.media3.exoplayer.upstream.DefaultLoadErrorHandlingPolicy
import androidx.media3.exoplayer.upstream.cache.LeastRecentlyUsedCacheEvictor
import androidx.media3.exoplayer.upstream.cache.SimpleCache
import java.io.File

/**
 * Shared bounded playback cache. The same cache is used by the full player and Shorts
 * so recently viewed segments can be reused without keeping whole videos in memory.
 */
object MediaPlaybackCache {
    private const val MAX_CACHE_BYTES = 256L * 1024L * 1024L
    @Volatile private var instance: SimpleCache? = null

    private fun cache(context: Context): SimpleCache {
        instance?.let { return it }
        return synchronized(this) {
            instance ?: SimpleCache(
                File(context.applicationContext.cacheDir, "mobster_media"),
                LeastRecentlyUsedCacheEvictor(MAX_CACHE_BYTES),
                StandaloneDatabaseProvider(context.applicationContext)
            ).also { instance = it }
        }
    }

    fun dataSourceFactory(context: Context, headers: Map<String, String> = emptyMap()): DataSource.Factory {
        val http = DefaultHttpDataSource.Factory()
            .setAllowCrossProtocolRedirects(true)
            .setDefaultRequestProperties(headers)
        val upstream = DefaultDataSource.Factory(context.applicationContext, http)
        return CacheDataSource.Factory()
            .setCache(cache(context))
            .setUpstreamDataSourceFactory(upstream)
            .setFlags(CacheDataSource.FLAG_IGNORE_CACHE_ON_ERROR)
    }

    fun mediaSourceFactory(context: Context, headers: Map<String, String> = emptyMap()) =
        DefaultMediaSourceFactory(dataSourceFactory(context, headers))
}
