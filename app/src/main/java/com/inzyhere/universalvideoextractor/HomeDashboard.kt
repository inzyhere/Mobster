package com.inzyhere.universalvideoextractor

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.foundation.layout.fillMaxSize

@Composable
fun HomeDashboard(
    onSearch: () -> Unit,
    onOpenNotifications: () -> Unit = {},
    onOpenMovies: () -> Unit = {},
    homeReselectKey: Int = 0,
    onOpenMusic: (() -> Unit)? = null,
    onOpenCommunity: () -> Unit = {}
) {
    VideoDiscoverySection(
        modifier = Modifier.fillMaxSize(),
        homeReselectKey = homeReselectKey,
        onSearch = onSearch,
        onOpenNotifications = onOpenNotifications,
        onOpenMovies = onOpenMovies,
        onOpenMusic = onOpenMusic,
        onOpenCommunity = onOpenCommunity,
    )
}
