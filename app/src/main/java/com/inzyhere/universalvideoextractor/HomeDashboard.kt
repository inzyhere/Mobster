package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowForward
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.MusicNote
import androidx.compose.material.icons.outlined.Movie
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.Tv
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

@Composable
fun HomeDashboard(
    darkMode: Boolean,
    onSearch: () -> Unit,
    onOpenDownloads: () -> Unit,
    onOpenSettings: () -> Unit,
    onToggleTheme: () -> Unit,
    onOpenSource: (String) -> Unit
) {
    val ink = MaterialTheme.colorScheme.onSurface
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val platforms = listOf(
        Triple("YouTube", "Videos · Shorts · Music", Color(0xFFFF3038)),
        Triple("Instagram", "Reels · Posts · Stories", Color(0xFFC13584)),
        Triple("TikTok", "Short videos", Color(0xFF25C8C8))
    )
    val categories = listOf(
        Triple("Music", Icons.Outlined.MusicNote, "music"),
        Triple("Movies", Icons.Outlined.Movie, "movies"),
        Triple("Series", Icons.Outlined.Tv, "series")
    )
    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(22.dp)
    ) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier.size(38.dp).clip(RoundedCornerShape(13.dp))
                    .background(MaterialTheme.colorScheme.primary),
                contentAlignment = Alignment.Center
            ) {
                Text("M", color = Color.White, fontWeight = FontWeight.Black)
            }
            Spacer(Modifier.width(11.dp))
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(1.dp)) {
                Text("Mobster", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                Text("YOUR DOWNLOAD SPACE", style = MaterialTheme.typography.labelSmall, color = muted)
            }
            IconButton(onClick = onSearch) { Icon(Icons.Outlined.Search, "Search") }
            IconButton(onClick = onOpenSettings) { Icon(Icons.Outlined.Settings, "Settings") }
        }

        Surface(
            onClick = onSearch,
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(17.dp),
            color = MaterialTheme.colorScheme.surfaceVariant
        ) {
            Row(Modifier.padding(horizontal = 15.dp, vertical = 14.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.Search, null, tint = muted)
                Spacer(Modifier.width(10.dp))
                Text("Search or paste a link", color = muted, style = MaterialTheme.typography.bodyMedium)
            }
        }

        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Trending videos", style = MaterialTheme.typography.headlineSmall)
                    Text("Open a platform to browse supported media", style = MaterialTheme.typography.bodySmall, color = muted)
                }
                Text("Explore", color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelLarge)
            }
            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                platforms.forEach { platform ->
                    val target = when (platform.first) {
                        "YouTube" -> "https://m.youtube.com"
                        "Instagram" -> "https://www.instagram.com"
                        else -> "https://www.tiktok.com"
                    }
                    Card(
                        onClick = { onOpenSource(target) },
                        modifier = Modifier.width(154.dp),
                        shape = RoundedCornerShape(20.dp),
                        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
                        elevation = CardDefaults.cardElevation(defaultElevation = if (darkMode) 0.dp else 3.dp)
                    ) {
                        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Box(
                                Modifier.fillMaxWidth().height(92.dp)
                                    .background(Brush.linearGradient(listOf(platform.third.copy(alpha = 0.92f), platform.third.copy(alpha = 0.45f)))),
                                contentAlignment = Alignment.Center
                            ) {
                                Box(
                                    Modifier.size(46.dp).clip(CircleShape).background(Color.White.copy(alpha = 0.95f)),
                                    contentAlignment = Alignment.Center
                                ) {
                                    Icon(Icons.Outlined.PlayArrow, null, tint = platform.third, modifier = Modifier.size(30.dp))
                                }
                            }
                            Column(Modifier.padding(start = 12.dp, end = 12.dp, bottom = 13.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                                Text(platform.first, style = MaterialTheme.typography.titleMedium)
                                Text(platform.second, style = MaterialTheme.typography.bodySmall, color = muted, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Text("Open platform", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
                                    Spacer(Modifier.width(4.dp))
                                    Icon(Icons.Outlined.ArrowForward, null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(13.dp))
                                }
                            }
                        }
                    }
                }
            }
        }

        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("Categories", style = MaterialTheme.typography.headlineSmall)
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                categories.forEach { category ->
                    Surface(
                        onClick = onSearch,
                        modifier = Modifier.weight(1f),
                        shape = RoundedCornerShape(19.dp),
                        color = MaterialTheme.colorScheme.surfaceVariant
                    ) {
                        Column(
                            Modifier.padding(vertical = 17.dp, horizontal = 5.dp),
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.spacedBy(9.dp)
                        ) {
                            Icon(category.second, null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(25.dp))
                            Text(category.first, style = MaterialTheme.typography.labelLarge, color = ink)
                        }
                    }
                }
            }
        }

        Column(verticalArrangement = Arrangement.spacedBy(11.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text("Top downloads", style = MaterialTheme.typography.headlineSmall, modifier = Modifier.weight(1f))
                Text("See all", color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelLarge)
            }
            Surface(
                onClick = onOpenDownloads,
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(21.dp),
                color = MaterialTheme.colorScheme.surfaceVariant
            ) {
                Row(Modifier.padding(17.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(
                        Modifier.size(44.dp).clip(RoundedCornerShape(13.dp))
                            .background(MaterialTheme.colorScheme.primary.copy(alpha = 0.12f)),
                        contentAlignment = Alignment.Center
                    ) {
                        Icon(Icons.Outlined.Download, null, tint = MaterialTheme.colorScheme.primary)
                    }
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Text("Your downloads", style = MaterialTheme.typography.titleMedium)
                        Text("View active transfers and saved files", style = MaterialTheme.typography.bodySmall, color = muted)
                    }
                    Icon(Icons.Outlined.ArrowForward, null, tint = muted)
                }
            }
        }

        Surface(
            onClick = onOpenDownloads,
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(20.dp),
            color = MaterialTheme.colorScheme.surface
        ) {
            Row(Modifier.padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.Info, null, tint = muted, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(9.dp))
                Text("Downloads are managed in one queue. Website support varies by source.", style = MaterialTheme.typography.bodySmall, color = muted)
            }
        }
        Spacer(Modifier.height(8.dp))
    }
}
