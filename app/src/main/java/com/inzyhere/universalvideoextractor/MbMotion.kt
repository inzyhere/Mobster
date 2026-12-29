package com.inzyhere.universalvideoextractor

import android.animation.ValueAnimator
import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

/** Use inside an existing button or selectable tab. The caller owns the action and its state. */
@Composable
internal fun MbIcon(
    glyph: MbGlyph,
    description: String?,
    modifier: Modifier = Modifier,
    selected: Boolean = false,
    tint: Color = LocalContentColor.current,
    selectedTint: Color = MobsterPalette.BrandRed,
    reducedMotion: Boolean = !ValueAnimator.areAnimatorsEnabled(),
    animateChange: Boolean = true
) {
    val progress = remember(glyph) { Animatable(1f) }
    var last by remember(glyph) { mutableStateOf(selected) }
    LaunchedEffect(glyph, selected, reducedMotion, animateChange) {
        val changed = last != selected
        last = selected
        if (changed && animateChange && !reducedMotion) {
            progress.snapTo(0f)
            progress.animateTo(1f, tween(if (glyph == MbGlyph.NOTIFICATIONS) 420 else 255, easing = LinearEasing))
        } else progress.snapTo(1f)
    }
    val resId = when {
        selected && glyph == MbGlyph.PLAY -> MbGlyph.PAUSE.normal
        selected && glyph == MbGlyph.DOWNLOAD -> MbGlyph.DOWNLOADED.normal
        selected -> glyph.selected
        else -> glyph.normal
    }
    Icon(
        painter = painterResource(resId),
        contentDescription = description,
        tint = if (selected) selectedTint else tint,
        modifier = modifier.size(24.dp).graphicsLayer {
            val t = if (reducedMotion) 1f else progress.value
            val bounce = sin(t * PI).toFloat()
            val amount = when {
                !selected -> -0.08f
                glyph == MbGlyph.LIKE -> 0.19f
                glyph == MbGlyph.NOTIFICATIONS || glyph == MbGlyph.SAVE -> 0f
                else -> 0.085f
            }
            scaleX = 1f + bounce * amount
            scaleY = scaleX
            rotationZ = if (selected && glyph == MbGlyph.NOTIFICATIONS)
                22f * (1f - t) * sin(4 * PI * t).toFloat() else 0f
            translationY = if (selected && glyph == MbGlyph.SAVE)
                5.dp.toPx() * (1f - t) * sin(2 * PI * t).toFloat() else 0f
        }
    )
}

/** Decorative artwork. Place the localized heading, explanation and recovery action outside it. */
@Composable
internal fun MbIllustration(
    scene: MbScene,
    modifier: Modifier = Modifier,
    reducedMotion: Boolean = !ValueAnimator.areAnimatorsEnabled(),
    dark: Boolean = MaterialTheme.colorScheme.background.luminance() < .5f
) {
    val state by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val paused = reducedMotion || !state.isAtLeast(Lifecycle.State.RESUMED)
    Box(modifier.width(280.dp).aspectRatio(320f / 224f)) {
        for (layer in scene.layers) key(scene, layer.light) {
            val base = Modifier.matchParentSize()
            val motion = if (paused || layer.keys.isEmpty()) base else {
                val loop = rememberInfiniteTransition(label = "Scene")
                val phase = loop.animateFloat(
                    initialValue = 0f,
                    targetValue = 1f,
                    animationSpec = infiniteRepeatable(tween(layer.duration, easing = LinearEasing)),
                    label = "Layer"
                )
                base.graphicsLayer {
                    val t = phase.value
                    val keys = layer.keys
                    var j = 1
                    while (j < keys.lastIndex && t > keys[j].time) j++
                    val a = keys[j - 1]
                    val b = keys[j]
                    val u = ((t - a.time) / (b.time - a.time)).coerceIn(0f, 1f)
                    val f = .5f - .5f * cos(PI * u).toFloat()
                    transformOrigin = TransformOrigin(layer.pivotX / 320f, layer.pivotY / 224f)
                    translationX = (a.x + (b.x - a.x) * f) * size.width / 320f
                    translationY = (a.y + (b.y - a.y) * f) * size.height / 224f
                    rotationZ = a.degrees + (b.degrees - a.degrees) * f
                }
            }
            Image(
                painter = painterResource(if (dark) layer.dark else layer.light),
                contentDescription = null,
                modifier = motion
            )
        }
    }
}

internal enum class MbTransition { FADE, FORWARD, BACK }

/** Use a stable state key. Avoid wrapping a media player or an already animated nav host. */
@Composable
internal fun <T> MbSwap(
    state: T,
    modifier: Modifier = Modifier,
    effect: MbTransition = MbTransition.FADE,
    reducedMotion: Boolean = !ValueAnimator.areAnimatorsEnabled(),
    content: @Composable (T) -> Unit
) {
    if (reducedMotion) {
        Box(modifier) { key(state) { content(state) } }
        return
    }
    val sign = if (LocalLayoutDirection.current == LayoutDirection.Rtl) -1 else 1
    val direction = if (effect == MbTransition.BACK) -sign else sign
    AnimatedContent(
        targetState = state,
        modifier = modifier,
        label = "Mobster screen",
        transitionSpec = {
            if (effect == MbTransition.FADE) {
                fadeIn(tween(180)) togetherWith fadeOut(tween(115))
            } else {
                (slideInHorizontally(tween(245)) { direction * it / 10 } + fadeIn(tween(190))) togetherWith
                    (slideOutHorizontally(tween(185)) { -direction * it / 18 } + fadeOut(tween(130)))
            }
        }
    ) { target -> content(target) }
}

/** Inline panel motion. Keep modal focus, scrims, back handling and gestures with the host. */
@Composable
internal fun MbPanel(
    visible: Boolean,
    modifier: Modifier = Modifier,
    reducedMotion: Boolean = !ValueAnimator.areAnimatorsEnabled(),
    content: @Composable () -> Unit
) {
    if (reducedMotion) {
        if (visible) Box(modifier) { content() }
        return
    }
    AnimatedVisibility(
        visible = visible,
        modifier = modifier,
        enter = slideInVertically(tween(250)) { it / 3 } + fadeIn(tween(175)),
        exit = slideOutVertically(tween(175)) { it / 3 } + fadeOut(tween(155))
    ) { content() }
}



/** A missing network is distinct from a failed provider or an empty result. */
internal fun mobsterEmptyScene(context: Context): MbScene {
    val offline = runCatching {
        val manager = context.getSystemService(ConnectivityManager::class.java) ?: return@runCatching false
        val network = manager.activeNetwork
        val caps = network?.let { manager.getNetworkCapabilities(it) }
        network == null || caps?.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) == false
    }.getOrDefault(false)
    return if (offline) MbScene.OFFLINE else MbScene.EMPTY_SEARCH
}
