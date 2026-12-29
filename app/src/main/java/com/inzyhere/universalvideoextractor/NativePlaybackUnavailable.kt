package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Info
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp

@Composable
internal fun NativePlaybackUnavailable(
    url: String,
    thumbnail: String,
    title: String,
    modifier: Modifier = Modifier,
    showReason: Boolean = true,
) {
    BoxWithConstraints(modifier.fillMaxSize().background(Color.Black), contentAlignment = Alignment.Center) {
        MobsterVideoPoster(url, thumbnail, title, Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
        val showLargeArtwork = maxHeight >= 250.dp && maxWidth >= 260.dp
        if (showReason) {
            Box(Modifier.matchParentSize().background(Color.Black.copy(alpha = .78f)))
            if (maxHeight < 112.dp || maxWidth < 190.dp) {
                Icon(Icons.Outlined.Info, contentDescription = "Native playback unavailable",
                    tint = Color.White, modifier = Modifier.size(24.dp))
            } else Column(Modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 12.dp),
                horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (showLargeArtwork)
                    MbIllustration(MbScene.PLAYBACK_ERROR, modifier = Modifier.width(108.dp), dark = true)
                else Icon(Icons.Outlined.Info, contentDescription = null, tint = Color.White, modifier = Modifier.size(28.dp))
                Text("Native playback unavailable", color = Color.White,
                    style = MaterialTheme.typography.titleSmall, textAlign = TextAlign.Center)
                Text(NativePlaybackAccess.MESSAGE, color = Color.White.copy(alpha = .85f),
                    style = MaterialTheme.typography.bodySmall, textAlign = TextAlign.Center)
            }
        }
    }
}
