package com.inzyhere.universalvideoextractor

import android.app.Application
import androidx.work.Configuration
import androidx.core.view.WindowCompat

class VidzapApplication : Application(), Configuration.Provider {
    override fun onCreate() {
        super.onCreate()
        // Keep every Activity's content below the system status/navigation bars.
        // This is applied centrally so secondary screens do not lose their top
        // tappable area on Android versions that enforce edge-to-edge layouts.
        registerActivityLifecycleCallbacks(object : ActivityLifecycleCallbacks {
            override fun onActivityCreated(activity: android.app.Activity, state: android.os.Bundle?) {
                WindowCompat.setDecorFitsSystemWindows(activity.window, true)
            }
            override fun onActivityStarted(activity: android.app.Activity) = Unit
            override fun onActivityResumed(activity: android.app.Activity) = Unit
            override fun onActivityPaused(activity: android.app.Activity) = Unit
            override fun onActivityStopped(activity: android.app.Activity) = Unit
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

