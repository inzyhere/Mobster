package com.inzyhere.universalvideoextractor

import android.app.Application
import coil.ImageLoader
import coil.ImageLoaderFactory
import coil.memory.MemoryCache
import coil.disk.DiskCache
import androidx.work.Configuration
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.core.view.WindowCompat
import android.util.Log
import com.google.android.gms.net.CronetProviderInstaller
import java.util.concurrent.TimeUnit

class VidzapApplication : Application(), Configuration.Provider, ImageLoaderFactory {
    @Volatile private var sharedImages:ImageLoader?=null
    override fun newImageLoader():ImageLoader=sharedImages ?: synchronized(this) {
        sharedImages ?: ImageLoader.Builder(this)
            .memoryCache { MemoryCache.Builder(this).maxSizePercent(0.18).build() }
            .diskCache { DiskCache.Builder().directory(cacheDir.resolve("mobster_public_images"))
                .maxSizeBytes(128L*1024*1024).build() }
            .components {
                add(MobsterImageCacheInterceptor())
                add(coil.decode.ImageDecoderDecoder.Factory())
            }
            .build().also { sharedImages=it }
    }
    override fun onTrimMemory(level:Int) {
        super.onTrimMemory(level)
        sharedImages?.memoryCache?.trimMemory(level)
    }
    override fun onCreate() {
        super.onCreate()
        MediaPlaybackCache.retireLegacyCaches(this)
        MobsterSession.initialize(this)
        // Resume durable submissions for the restored account, independent of any editor.
        MobsterBackgroundUploads.start(this)
        MobsterExternalSubscriptions.start()
        MobsterAccountRecommendationSignals.start()
        MobsterCloudInteractions.start(this)
        // The recommendation worker uses account-scoped interaction signals and
        // local model caches to suggest downloads; it never downloads media automatically.
        runCatching {
            DownloadRecommendationWorker.scheduleCheck(this)
            val recommendationWork = PeriodicWorkRequestBuilder<DownloadRecommendationWorker>(
                24, TimeUnit.HOURS
            ).build()
            WorkManager.getInstance(this).enqueueUniquePeriodicWork(
                DownloadRecommendationWorker.UNIQUE_WORK_NAME,
                ExistingPeriodicWorkPolicy.KEEP,
                recommendationWork
            )
        }.onFailure {
            Log.w("MobsterDownloadTips", "Could not schedule smart download suggestions.", it)
        }
        // The Play Services Cronet provider is installed asynchronously. Player
        // creation remains non-blocking and keeps DefaultHttpDataSource as its
        // fallback until the provider is ready.
        runCatching {
            CronetProviderInstaller.installProvider(this)
                .addOnCompleteListener { task ->
                    if (task.isSuccessful) {
                        Log.i("MobsterCronet", "Google Play services Cronet provider is ready.")
                    } else {
                        Log.w("MobsterCronet", "Cronet provider unavailable; playback will use HTTP fallback.", task.exception)
                    }
                }
        }.onFailure {
            Log.w("MobsterCronet", "Could not request Cronet provider installation.", it)
        }
        // Keep every Activity's content below the system status/navigation bars.
        // This is applied centrally so secondary screens do not lose their top
        // tappable area on Android versions that enforce edge-to-edge layouts.
        var startedActivities = 0
        val mainHandler = android.os.Handler(android.os.Looper.getMainLooper())
        val pauseBackgroundPlayback = Runnable {
            if (startedActivities == 0) MobsterPlaybackService.pauseForBackground()
        }
        registerActivityLifecycleCallbacks(object : ActivityLifecycleCallbacks {
            override fun onActivityCreated(activity: android.app.Activity, state: android.os.Bundle?) {
                WindowCompat.setDecorFitsSystemWindows(activity.window, true)
            }
            override fun onActivityStarted(activity: android.app.Activity) {
                if (startedActivities == 0) {
                    MobsterPlaybackService.restoreVideoSession()
                    MobsterNativePush.schedule()
                    MobsterExternalSubscriptions.refreshAsync()
                }
                startedActivities++
                MobsterNativePush.setForeground(true)
                mainHandler.removeCallbacks(pauseBackgroundPlayback)
            }
            override fun onActivityResumed(activity: android.app.Activity) = Unit
            override fun onActivityPaused(activity: android.app.Activity) = Unit
            override fun onActivityStopped(activity: android.app.Activity) {
                startedActivities = (startedActivities - 1).coerceAtLeast(0)
                if (startedActivities == 0) {
                    MobsterNativePush.setForeground(false)
                    mainHandler.postDelayed(pauseBackgroundPlayback, 350L)
                }
            }
            override fun onActivitySaveInstanceState(activity: android.app.Activity, outState: android.os.Bundle) = Unit
            override fun onActivityDestroyed(activity: android.app.Activity) = Unit
        })
    }
    override val workManagerConfiguration: Configuration
        get() = Configuration.Builder()
            .setMaxSchedulerLimit(20)
            .setExecutor(java.util.concurrent.Executors.newFixedThreadPool(3))
            .setWorkerCoroutineContext(kotlinx.coroutines.Dispatchers.IO.limitedParallelism(3))
            .build()
}

