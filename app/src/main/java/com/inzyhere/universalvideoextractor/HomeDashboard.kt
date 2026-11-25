package com.inzyhere.universalvideoextractor

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.foundation.layout.fillMaxSize

@Composable
fun HomeDashboard(
    darkMode: Boolean,
    onSearch: () -> Unit,
    onOpenDownloads: () -> Unit,
    onOpenSettings: () -> Unit,
    onToggleTheme: () -> Unit,
    onOpenSource: (String) -> Unit,
    onOpenHistory: () -> Unit = {},
    onOpenShorts: () -> Unit = {},
    homeReselectKey: Int = 0
) {
    VideoDiscoverySection(
        modifier = Modifier.fillMaxSize(),
        homeReselectKey = homeReselectKey,
        onSearch = onSearch,
        onOpenDownloads = onOpenDownloads,
        onOpenSettings = onOpenSettings,
        onOpenHistory = onOpenHistory,
        onOpenShorts = onOpenShorts,
        onToggleTheme = onToggleTheme,
        darkMode = darkMode
    )
}
