package com.inzyhere.universalvideoextractor

import android.content.Context
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.datasource.HttpDataSource
import androidx.media3.datasource.cache.CacheDataSource
import androidx.media3.datasource.cache.CacheKeyFactory
import androidx.media3.datasource.DataSpec
import android.util.Log
import androidx.media3.datasource.cache.LeastRecentlyUsedCacheEvictor
import androidx.media3.datasource.cache.SimpleCache
import androidx.media3.datasource.cronet.CronetDataSource
import androidx.media3.datasource.cronet.CronetUtil
import androidx.media3.database.StandaloneDatabaseProvider
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import org.chromium.net.CronetEngine

/**
 * Shared bounded playback cache. The full player and Shorts reuse recently viewed
 * media segments without keeping entire videos in memory.
 *
 * VidMate's player uses a Cronet-backed Media3 datasource. Mobster mirrors that
 * transport option without requiring an embedded Cronet binary: use an installed,
 * non-fallback Cronet provider when Android can supply one, otherwise keep the
 * smaller DefaultHttpDataSource path.
 */
@OptIn(UnstableApi::class)
object MediaPlaybackCache {
    private const val MAX_CACHE_BYTES = 256L * 1024L * 1024L
    private val cacheKeyFactory = object : CacheKeyFactory {
        override fun buildCacheKey(dataSpec: DataSpec): String {
            val base = dataSpec.key ?: dataSpec.uri.toString()
            val headers = dataSpec.httpRequestHeaders.entries
                .sortedBy { it.key.lowercase() }
                .joinToString("\n") { "${it.key.lowercase()}:${it.value}" }
            val digest = MessageDigest.getInstance("SHA-256")
                .digest((base + "\u0000" + headers).toByteArray(Charsets.UTF_8))
            return "mobster:" + digest.joinToString("") { "%02x".format(it) }
        }
    }
    @Volatile private var instance: SimpleCache? = null
    @Volatile private var sharedCronetEngine: CronetEngine? = null
    private val cronetExecutor: ExecutorService by lazy {
        Executors.newSingleThreadExecutor { runnable ->
            Thread(runnable, "mobster-cronet-callbacks").apply { isDaemon = true }
        }
    }

    private fun cache(context: Context): SimpleCache {
        instance?.let { return it }
        return synchronized(this) {
            instance ?: SimpleCache(
                File(context.applicationContext.cacheDir, "mobster_media"),
                LeastRecentlyUsedCacheEvictor(MAX_CACHE_BYTES),
                StandaloneDatabaseProvider(context.applicationContext)
            ).also {
                instance = it
                Log.i("MobsterPlaybackMetrics", "media_cache_initialized max_bytes=$MAX_CACHE_BYTES")
            }
        }
    }

    /**
     * Returns null when no suitable Cronet provider is installed. CronetUtil
     * deliberately excludes Java/fallback providers; in that case Media3's
     * DefaultHttpDataSource is more efficient and remains the safe baseline.
     */
    private fun cronetEngine(context: Context): CronetEngine? {
        sharedCronetEngine?.let { return it }
        return synchronized(this) {
            sharedCronetEngine ?: runCatching {
                CronetUtil.buildCronetEngine(context.applicationContext, null, true)
            }.getOrNull()?.also { sharedCronetEngine = it }
        }
    }

    private fun httpFactory(context: Context, headers: Map<String, String>): HttpDataSource.Factory {
        val engine = cronetEngine(context)
        if (engine != null) {
            return runCatching {
                CronetDataSource.Factory(engine, cronetExecutor)
                    .setDefaultRequestProperties(headers)
                    .setConnectionTimeoutMs(5_000)
                    .setReadTimeoutMs(12_000)
                    .setHandleSetCookieRequests(true)
            }.getOrElse {
                DefaultHttpDataSource.Factory()
                    .setConnectTimeoutMs(5_000)
                    .setReadTimeoutMs(12_000)
                    .setAllowCrossProtocolRedirects(true)
                    .setDefaultRequestProperties(headers)
            }
        }
        return DefaultHttpDataSource.Factory()
            .setConnectTimeoutMs(5_000)
            .setReadTimeoutMs(12_000)
            .setAllowCrossProtocolRedirects(true)
            .setDefaultRequestProperties(headers)
    }

    fun dataSourceFactory(context: Context, headers: Map<String, String> = emptyMap()): DataSource.Factory {
        val upstream = DefaultDataSource.Factory(
            context.applicationContext,
            httpFactory(context.applicationContext, headers)
        )
        return CacheDataSource.Factory()
            .setCache(cache(context))
            .setCacheKeyFactory(cacheKeyFactory)
            .setUpstreamDataSourceFactory(upstream)
            .setFlags(CacheDataSource.FLAG_IGNORE_CACHE_ON_ERROR)
            .setEventListener(object : CacheDataSource.EventListener {
                override fun onCachedBytesRead(cacheSizeBytes: Long, cachedBytesRead: Long) {
                    Log.d(
                        "MobsterPlaybackMetrics",
                        "media_cache_hit bytes=$cachedBytesRead cache_bytes=$cacheSizeBytes"
                    )
                }

                override fun onCacheIgnored(reason: Int) {
                    Log.w("MobsterPlaybackMetrics", "media_cache_ignored reason=$reason")
                }
            })
    }

    fun mediaSourceFactory(context: Context, headers: Map<String, String> = emptyMap()) =
        DefaultMediaSourceFactory(dataSourceFactory(context, headers))
}
