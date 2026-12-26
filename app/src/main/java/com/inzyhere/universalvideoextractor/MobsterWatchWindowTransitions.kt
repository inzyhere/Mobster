package com.inzyhere.universalvideoextractor

internal enum class MobsterWatchWindowMode { PORTRAIT, FULLSCREEN }

/** Mode changes own window policy, not the asynchronously delivered configuration. */
internal class MobsterWatchWindowTransitions {
    var mode: MobsterWatchWindowMode? = null
        private set
    fun update(fullscreen: Boolean): MobsterWatchWindowMode? {
        val target = if (fullscreen) MobsterWatchWindowMode.FULLSCREEN else MobsterWatchWindowMode.PORTRAIT
        if (target == mode) return null
        mode = target
        return target
    }
    fun reset(): Boolean {
        val owned = mode != null
        mode = null
        return owned
    }
}

