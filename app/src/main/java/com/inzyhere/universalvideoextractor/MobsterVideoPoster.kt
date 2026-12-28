package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import coil.compose.AsyncImage

/** Same poster policy on Home, watch recommendations and before a decoded frame.
 * Native asset artwork is authorized by the account-scoped nativePoster path;
 * provider artwork has a finite, deduplicated list of exact-video candidates. */
@Composable
internal fun MobsterVideoPoster(
    sourceUrl: String,
    providerPoster: String,
    contentDescription: String?,
    modifier: Modifier = Modifier,
    contentScale: ContentScale = ContentScale.Fit,
    fallback: @Composable BoxScope.() -> Unit = {}
) {
    val nativeReference = nativeMusicCoverReference(sourceUrl, BuildConfig.MOBSTER_ACCOUNT_API_URL)
    val posters: List<Any> = if (nativeReference != null) {
        listOfNotNull(nativePoster(nativeReference, audioOnly = sourceUrl.startsWith("mobster-audio:")))
    } else {
        remember(sourceUrl, providerPoster) {
            MobsterPlaybackRouter.publicPosterCandidates(sourceUrl, providerPoster)
        }
    }
    var index by remember(sourceUrl, posters) { mutableIntStateOf(0) }
    val poster = posters.getOrNull(index)
    Box(modifier, contentAlignment = Alignment.Center) {
        if (poster != null) {
            AsyncImage(
                model = poster,
                contentDescription = contentDescription,
                modifier = Modifier.fillMaxSize(),
                contentScale = contentScale,
                onError = { if (posters.getOrNull(index) == poster) index++ }
            )
        } else {
            fallback()
        }
    }
}
