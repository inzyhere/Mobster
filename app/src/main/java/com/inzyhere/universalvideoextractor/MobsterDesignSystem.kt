package com.inzyhere.universalvideoextractor

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.material.icons.outlined.ChevronRight
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material3.IconButton
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.selection.selectable
import androidx.compose.ui.semantics.Role
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.graphics.luminance
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.AddCircle
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.SmartDisplay
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.AddCircleOutline
import androidx.compose.material.icons.outlined.MusicNote
import androidx.compose.material.icons.outlined.PersonOutline
import androidx.compose.material.icons.outlined.SmartDisplay
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.runtime.staticCompositionLocalOf
import dev.chrisbanes.haze.HazeState
import dev.chrisbanes.haze.HazeStyle
import dev.chrisbanes.haze.HazeTint
import dev.chrisbanes.haze.hazeEffect
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/** Compact, consistent tokens for a media-first Android interface. */
internal object MobsterSpacing {
    val xxs: Dp = 4.dp
    val xs: Dp = 8.dp
    val sm: Dp = 12.dp
    val md: Dp = 16.dp
    val lg: Dp = 20.dp
    val xl: Dp = 24.dp
    val xxl: Dp = 32.dp
}

internal object MobsterCorners {
    val control: Dp = 10.dp
    val card: Dp = 12.dp
    val panel: Dp = 14.dp
    val sheet: Dp = 22.dp
}

internal object MobsterTouchTarget {
    val minimum: Dp = 48.dp
}

@Composable
internal fun MobsterSectionHeading(
    title: String,
    modifier: Modifier = Modifier,
    description: String? = null
) {
    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xxs)
    ) {
        Text(
            title,
            style = MaterialTheme.typography.titleSmall,
            color = MaterialTheme.colorScheme.onSurface,
            fontWeight = FontWeight.SemiBold
        )
        if (!description.isNullOrBlank()) {
            Text(
                description,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
    }
}

@Composable
internal fun MobsterPageHeading(
    kicker: String? = null,
    title: String,
    description: String? = null,
    modifier: Modifier = Modifier
) {
    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xxs)
    ) {
        if (!kicker.isNullOrBlank()) Text(
            kicker.uppercase(),
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.primary,
            fontWeight = FontWeight.Bold
        )
        Text(
            title,
            style = MaterialTheme.typography.headlineLarge,
            fontWeight = FontWeight.Bold
        )
        if (!description.isNullOrBlank()) {
            Text(
                description,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
    }
}

@Composable
internal fun MobsterSettingsPanel(
    title: String,
    modifier: Modifier = Modifier,
    content: @Composable ColumnScope.() -> Unit
) {
    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)
    ) {
        MobsterSectionHeading(title.lowercase().replaceFirstChar { it.uppercase() })
        Column(
            modifier = Modifier.fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs),
            content = content
        )
    }
}

/** Only the root app scene is a backdrop source. Foreground controls are never blurred. */
internal val LocalMobsterBackdrop = staticCompositionLocalOf<HazeState?> { null }

@Composable
internal fun Modifier.mobsterBackdrop(light: Boolean, tint: Color = MobsterPalette.clearGlassFill(light)): Modifier {
    val state = LocalMobsterBackdrop.current
    val base = if (light) MobsterPalette.LightBackground else MobsterPalette.DarkBackground
    return if (state != null) hazeEffect(state, style = HazeStyle(
        backgroundColor = base,
        tints = listOf(HazeTint(tint)),
        blurRadius = 12.dp,
        noiseFactor = 0f,
        fallbackTint = HazeTint(MobsterPalette.glassFill(light))
    )) else background(MobsterPalette.glassFill(light))
}

/** Floating native destination capsule with one active pill. */
@Composable
internal fun MobsterBottomBar(
    selectedTab: Int,
    immersive: Boolean = false,
    onSelect: (Int) -> Unit
) {
    data class Destination(val tab: Int, val label: String, val icon: MbGlyph)

    val destinations = listOf(
        Destination(0, "Home", MbGlyph.HOME),
        Destination(2, "Discover", MbGlyph.DISCOVER),
        Destination(13, "Create", MbGlyph.CREATE),
        Destination(12, "Music", MbGlyph.MUSIC),
        Destination(5, "Me", MbGlyph.ME)
    )

    val light = !immersive && MaterialTheme.colorScheme.background.luminance() > .5f
    val foreground = if (light) MobsterPalette.LightForeground else MobsterPalette.DarkForeground
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .navigationBarsPadding()
            .padding(horizontal = 12.dp, vertical = 4.dp)
            .clip(RoundedCornerShape(34.dp)).mobsterBackdrop(light),
        shape = RoundedCornerShape(34.dp),
        color = Color.Transparent,
        contentColor = foreground,
        border = BorderStroke(1.dp, MobsterPalette.White.copy(alpha = if (light) .65f else .28f)),
        tonalElevation = 0.dp,
        shadowElevation = 0.dp
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 68.dp)
                    .padding(horizontal = 5.dp, vertical = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(2.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                destinations.forEach { destination ->
                    val selected = when (destination.tab) {
                        13 -> selectedTab == 13
                        5 -> selectedTab == 5 || selectedTab == 1
                        else -> selectedTab == destination.tab
                    }
                    val iconScale by animateFloatAsState(
                        targetValue = if (selected) 1.06f else 1f,
                        label = "Mobster navigation selection"
                    )
                    Column(
                        modifier = Modifier
                            .weight(1f)
                            .heightIn(min = 52.dp)
                            .clip(RoundedCornerShape(26.dp))
                            .background(if (selected) MobsterPalette.selectedGlassFill(light) else Color.Transparent)
                            .selectable(selected = selected, role = Role.Tab, onClick = { onSelect(destination.tab) })
                            .padding(vertical = 5.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(2.dp)
                    ) {
                        MbIcon(
                            glyph = destination.icon,
                            description = null,
                            selected = selected,
                            animateChange = false,
                            modifier = Modifier.size(24.dp).graphicsLayer { scaleX = iconScale; scaleY = iconScale },
                            tint = foreground, selectedTint = MobsterPalette.BrandRed
                        )
                        Text(
                            destination.label,
                            style = MaterialTheme.typography.labelSmall.copy(fontSize = 11.5.sp),
                            color = foreground,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
                            maxLines = 1
                        )
                    }
                }
            }
        }
    }
}

/** Flat grouping surface: let content and whitespace define the section. */
@Composable
internal fun MobsterSectionCard(
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit
) {
    Surface(
        modifier = modifier,
        shape = RoundedCornerShape(MobsterCorners.panel),
        color = MaterialTheme.colorScheme.background,
        contentColor = MaterialTheme.colorScheme.onBackground,
        tonalElevation = 0.dp,
        shadowElevation = 0.dp,
        content = content
    )
}

/** Existing profile, notification and upload panels use the same standard. */
@Composable
internal fun MobsterGlassSurface(
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit
) = MobsterSectionCard(modifier, content)

@Composable
internal fun MobsterListRow(
    icon: ImageVector,
    title: String,
    modifier: Modifier = Modifier,
    subtitle: String? = null,
    highlighted: Boolean = false,
    onClick: (() -> Unit)? = null,
    horizontalPadding: Dp = MobsterSpacing.md,
    trailing: (@Composable () -> Unit)? = null
) {
    Row(
        modifier = modifier.fillMaxWidth()
            .heightIn(min = MobsterTouchTarget.minimum)
            .then(if (onClick != null) Modifier.clickable(role = Role.Button, onClick = onClick) else Modifier)
            .padding(horizontal = horizontalPadding, vertical = MobsterSpacing.xs),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)
    ) {
        Icon(icon, null, Modifier.size(24.dp),
            tint = if (highlighted) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onBackground)
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(title, style = MaterialTheme.typography.bodyLarge,
                fontWeight = if (highlighted) FontWeight.SemiBold else FontWeight.Normal,
                color = MaterialTheme.colorScheme.onBackground)
            if (!subtitle.isNullOrBlank()) Text(subtitle,
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (trailing != null) trailing()
        else if (onClick != null) Icon(Icons.Outlined.ChevronRight, null,
            Modifier.size(20.dp), tint = MaterialTheme.colorScheme.onBackground.copy(alpha = .65f))
    }
}

@Composable
internal fun MobsterBackAction(onBack: () -> Unit) {
    IconButton(onClick = onBack) {
        Icon(Icons.Outlined.ArrowBack, "Back", tint = MaterialTheme.colorScheme.onBackground)
    }
}

/** Shared native pushed-screen header. Root screens can omit Back and retain their own primary content. */
@Composable
internal fun MobsterNativeTopBar(
    title: String,
    onBack: (() -> Unit)? = null,
    modifier: Modifier = Modifier,
    close: Boolean = false,
    backEnabled: Boolean = true,
    actions: @Composable RowScope.() -> Unit = {}
) {
    Row(
        modifier = modifier.fillMaxWidth().heightIn(min = 56.dp)
            .padding(start = if (onBack == null) MobsterSpacing.md else MobsterSpacing.xxs,
                end = MobsterSpacing.xs),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)
    ) {
        if (onBack != null) IconButton(onClick = onBack, enabled = backEnabled) {
            Icon(if (close) Icons.Outlined.Close else Icons.Outlined.ArrowBack,
                if (close) "Close" else "Back", tint = MaterialTheme.colorScheme.onBackground)
        }
        Text(title, modifier = Modifier.weight(1f),
            style = MaterialTheme.typography.titleLarge,
            color = MaterialTheme.colorScheme.onBackground,
            maxLines = 1, overflow = TextOverflow.Ellipsis)
        actions()
    }
}

/** Content-first loading/empty/error/offline messaging; callers own actual state and recovery. */
@Composable
internal fun MobsterStateMessage(
    title: String,
    description: String? = null,
    modifier: Modifier = Modifier,
    actionLabel: String? = null,
    onAction: (() -> Unit)? = null,
    scene: MbScene? = null
) {
    Column(modifier.fillMaxWidth().padding(MobsterSpacing.lg),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
        if (scene != null) MbSwap(scene) { current -> MbIllustration(current, modifier = Modifier.width(180.dp)) }
        Text(title, style = MaterialTheme.typography.titleMedium,
            color = MaterialTheme.colorScheme.onBackground)
        if (!description.isNullOrBlank()) Text(description,
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        if (!actionLabel.isNullOrBlank() && onAction != null) {
            TextButton(onClick = onAction) { Text(actionLabel) }
        }
    }
}

@Composable
internal fun MobsterUnderlineTab(label: String, selected: Boolean, onClick: () -> Unit) {
    Column(
        Modifier.heightIn(min = MobsterTouchTarget.minimum)
            .selectable(selected, role = Role.Tab, onClick = onClick)
            .padding(horizontal = 12.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center
    ) {
        Text(label, style = MaterialTheme.typography.titleSmall,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
            color = MaterialTheme.colorScheme.onSurface, maxLines = 1)
        Box(Modifier.padding(top = 6.dp).size(width = 28.dp, height = 3.dp)
            .clip(RoundedCornerShape(2.dp))
            .background(if (selected) MaterialTheme.colorScheme.primary else Color.Transparent))
    }
}


/** Balanced outline action with a real, optional metric, not a fabricated zero. */
@Composable
internal fun MobsterFeedAction(
    icon: ImageVector, description: String, onClick: () -> Unit,
    modifier: Modifier = Modifier, label: String? = null, selected: Boolean = false, enabled: Boolean = true
) {
    Row(modifier.defaultMinSize(minWidth = 48.dp, minHeight = 48.dp)
        .clip(RoundedCornerShape(8.dp))
        .clickable(enabled = enabled, role = Role.Button, onClickLabel = description, onClick = onClick)
        .padding(horizontal = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.Center
    ) {
        val glyph = when (icon.name.substringAfterLast('.')) {
            "ThumbUp", "Favorite", "FavoriteBorder" -> MbGlyph.LIKE
            "Bookmark", "BookmarkBorder" -> MbGlyph.SAVE
            else -> null
        }
        if (glyph != null) MbIcon(glyph, description, Modifier.size(21.dp), selected = selected,
            tint = MaterialTheme.colorScheme.onBackground, selectedTint = MaterialTheme.colorScheme.primary)
        else Icon(icon, description, Modifier.size(21.dp),
            tint = if (selected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onBackground)
        if (!label.isNullOrBlank()) Text(label, Modifier.padding(start = 5.dp),
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}


/** Compact horizontal media actions; functional grouping without stacking icons above labels. */
@Composable
internal fun MobsterWatchAction(icon: ImageVector, label: String, selected: Boolean = false,
                                enabled: Boolean = true, onClick: () -> Unit) {
    Row(Modifier.heightIn(min = 48.dp).clip(RoundedCornerShape(28.dp))
        .background(MaterialTheme.colorScheme.surfaceVariant)
        .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
        .padding(horizontal = 14.dp, vertical = 10.dp),
        horizontalArrangement = Arrangement.spacedBy(7.dp),
        verticalAlignment = Alignment.CenterVertically) {
        val tint = if (!enabled) MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = .55f)
            else if (selected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface
        Icon(icon, contentDescription = null, modifier = Modifier.size(20.dp), tint = tint)
        Text(label, style = MaterialTheme.typography.labelLarge, color = tint, maxLines = 1)
    }
}

/** Visual selection marker for exclusive native sheet choices. */
@Composable
internal fun MobsterChoiceMark(selected: Boolean) {
    Box(Modifier.size(28.dp), contentAlignment = Alignment.Center) {
        if (selected) Icon(Icons.Outlined.Check, "Selected", Modifier.size(22.dp),
            tint = MaterialTheme.colorScheme.onBackground)
    }
}
