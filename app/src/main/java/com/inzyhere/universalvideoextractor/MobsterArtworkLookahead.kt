package com.inzyhere.universalvideoextractor

import android.app.ActivityManager
import android.os.PowerManager
import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.platform.LocalContext
import coil.imageLoader
import coil.request.ImageRequest
import coil.request.SuccessResult
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged

/** Never compete with active playback by speculatively fetching media bytes. */
internal object MobsterArtworkBudget {
    fun allowsPrefetch(context: Context): Boolean = try {
        val manager = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val memory = context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        val power = context.getSystemService(Context.POWER_SERVICE) as PowerManager
        val memoryInfo = ActivityManager.MemoryInfo().also(memory::getMemoryInfo)
        val caps = manager.activeNetwork?.let(manager::getNetworkCapabilities)
        !memory.isLowRamDevice && !memoryInfo.lowMemory && !power.isPowerSaveMode &&
            caps?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) == true &&
            caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED) &&
            manager.restrictBackgroundStatus != ConnectivityManager.RESTRICT_BACKGROUND_STATUS_ENABLED
    } catch (_: Exception) { false }

    fun upcoming(lastVisible: Int, total: Int, depth: Int): IntRange {
        if (total <= 0 || depth <= 0 || lastVisible >= total - 1) return IntRange.EMPTY
        val first = (lastVisible + 1).coerceAtLeast(0)
        return first until minOf(total, first + depth.coerceIn(1, 6))
    }

    fun allowedUrl(url: String): Boolean = try {
        val uri = java.net.URI(url)
        // Speculate only on reusable, credential-free posters. A signed or
        // private URL would bypass the shared cache and be fetched again when
        // the actual cell arrives. Visible requests keep their own normal path.
        url.length <= 4096 && uri.scheme.equals("https", true) &&
            !uri.host.isNullOrBlank() && uri.rawUserInfo == null && uri.port in listOf(-1, 443) &&
            uri.rawQuery == null && uri.rawFragment == null && !MobsterPrivateMedia.isGateway(url) &&
            !uri.path.orEmpty().startsWith("/v1/media/private-original/", ignoreCase = true) &&
            MobsterImageCachePolicy.network(url, false, null)?.memoryAllowed == true
    } catch (_: Exception) { false }
}

/**
 * A single sequential, cancellable Coil warm-up per visible surface. Coil's
 * shared disk/memory cache is reused by real image requests. This is not a
 * second image cache, nor a media-stream downloader.
 */
@Composable
internal fun MobsterArtworkLookahead(
    enabled: Boolean,
    generation: Any?,
    width: Int,
    height: Int,
    urls: () -> List<String>
) {
    val context = LocalContext.current
    val latestUrls = rememberUpdatedState(urls)
    LaunchedEffect(context, enabled, generation, width, height) {
        if (!enabled) return@LaunchedEffect
        MobsterInstantPlaybackEngine.observeTuning(context)
        val warmed = LinkedHashMap<String, Long>(64, .75f, true)
        snapshotFlow {
            latestUrls.value().asSequence().filter(MobsterArtworkBudget::allowedUrl)
                .distinct().take(6).toList()
        }.distinctUntilChanged().combine(MobsterInstantPlaybackEngine.speculativePauseUntil) { candidates, deadline ->
            candidates to deadline
        }.collectLatest { (candidates, deadline) ->
            // A new pressure signal cancels an in-flight speculative image load.
            val remaining = deadline - android.os.SystemClock.elapsedRealtime()
            if (remaining > 0L) delay(remaining)
            // A brief quiet period avoids downloading skipped cards during flings.
            delay(100)
            if (MobsterInstantPlaybackEngine.speculationPaused() || !MobsterArtworkBudget.allowsPrefetch(context)) return@collectLatest
            for (url in candidates) {
                if (MobsterInstantPlaybackEngine.speculationPaused() || !MobsterArtworkBudget.allowsPrefetch(context)) break
                val now = android.os.SystemClock.elapsedRealtime()
                if (warmed[url]?.let { now - it < 120_000L } == true) continue
                try {
                    val request = ImageRequest.Builder(context)
                        .data(url).size(width, height).build()
                    if (context.imageLoader.execute(request) is SuccessResult) {
                        warmed[url] = now
                        while (warmed.size > 128) warmed.remove(warmed.keys.first())
                    }
                } catch (e: CancellationException) { throw e }
                catch (_: Exception) { /* Visible images retain their normal loading path. */ }
            }
        }
    }
}
