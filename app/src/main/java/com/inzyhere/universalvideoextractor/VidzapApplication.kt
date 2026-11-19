package com.inzyhere.universalvideoextractor

import android.app.Application
import androidx.work.Configuration

/**
 * Keeps a bounded number of independent download jobs active at once.
 * Each job can also use a small number of concurrent HLS/DASH fragments.
 */
class VidzapApplication : Application(), Configuration.Provider {
    override val workManagerConfiguration: Configuration
        get() = Configuration.Builder()
            .setMaxSchedulerLimit(3)
            .build()
}
