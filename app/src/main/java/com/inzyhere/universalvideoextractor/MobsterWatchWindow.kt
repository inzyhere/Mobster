package com.inzyhere.universalvideoextractor

import android.app.Activity
import android.content.pm.ActivityInfo
import android.view.View
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import java.lang.ref.WeakReference

/** One stable foreground watch host owns orientation through queue/mode changes. */
internal class MobsterWatchWindow(activity: Activity) {
    private val host = WeakReference(activity)
    private val restoreOrientation = if (activity is MainActivity || activity is DiscoverySearchActivity)
        ActivityInfo.SCREEN_ORIENTATION_PORTRAIT else activity.requestedOrientation
    private val transitions = MobsterWatchWindowTransitions()
    private data class Bars(val flags: Int, val behavior: Int, val status: Boolean, val navigation: Boolean)
    private var originalBars: Bars? = null

    fun update(fullscreen: Boolean) {
        val activity = host.get()?.takeUnless { it.isFinishing || it.isDestroyed } ?: return
        when (transitions.update(fullscreen)) {
            MobsterWatchWindowMode.FULLSCREEN -> {
                val decor = activity.window.decorView
                val controller = WindowCompat.getInsetsController(activity.window, decor)
                val insets = ViewCompat.getRootWindowInsets(decor)
                originalBars = Bars(decor.systemUiVisibility, controller.systemBarsBehavior,
                    insets?.isVisible(WindowInsetsCompat.Type.statusBars()) ?: true,
                    insets?.isVisible(WindowInsetsCompat.Type.navigationBars()) ?: true)
                requestOrientation(activity, ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE)
                decor.systemUiVisibility = decor.systemUiVisibility or View.SYSTEM_UI_FLAG_FULLSCREEN or
                    View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or
                    View.SYSTEM_UI_FLAG_LAYOUT_STABLE or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or
                    View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                controller.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                controller.hide(WindowInsetsCompat.Type.systemBars())
            }
            MobsterWatchWindowMode.PORTRAIT -> {
                requestOrientation(activity, ActivityInfo.SCREEN_ORIENTATION_PORTRAIT)
                restoreBars(activity)
            }
            null -> Unit
        }
    }

    private fun requestOrientation(activity: Activity, orientation: Int) {
        if (activity.requestedOrientation != orientation) activity.requestedOrientation = orientation
    }

    private fun restoreBars(activity: Activity) {
        val bars = originalBars ?: return
        originalBars = null
        val decor = activity.window.decorView
        val controller = WindowCompat.getInsetsController(activity.window, decor)
        decor.systemUiVisibility = bars.flags
        controller.systemBarsBehavior = bars.behavior
        if (bars.status) controller.show(WindowInsetsCompat.Type.statusBars()) else controller.hide(WindowInsetsCompat.Type.statusBars())
        if (bars.navigation) controller.show(WindowInsetsCompat.Type.navigationBars()) else controller.hide(WindowInsetsCompat.Type.navigationBars())
    }

    fun release() {
        if (!transitions.reset()) return
        val activity = host.get()?.takeUnless { it.isFinishing || it.isDestroyed || it.isChangingConfigurations }
        if (activity != null) {
            restoreBars(activity)
            requestOrientation(activity, restoreOrientation)
        }
        originalBars = null
    }
}
