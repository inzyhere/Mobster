package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import android.content.SharedPreferences
import android.graphics.drawable.ColorDrawable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.LocalContentColor
import androidx.compose.runtime.CompositionLocalProvider
import android.app.Activity
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.core.view.WindowInsetsControllerCompat
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/**
 * Mobster brand palette — the only approved UI colour source.
 * Light and dark surfaces and foregrounds follow MOBSTER_BRAND.md.
 * Pure black and white remain available for content/contrast overlays.
 * Neutral contrast colors are centralized here; keep brand red as the only accent.
 */
internal object MobsterPalette {
    val BrandRed = Color(0xFFE5092A)
    val Black = Color(0xFF000000)
    val White = Color(0xFFFFFFFF)
    val LightBackground = White
    val LightForeground = Color(0xFF1E1E1E)
    val DarkBackground = Color(0xFF0C0F14)
    val DarkForeground = Color(0xFFF5F5F5)
    // Dedicated floating glass tint and opaque content from the approved brand kit.
    val LightGlass = Color(0xFFF1F2F6)
    val DarkGlass = Color(0xFF2B3036)
    val LightGlassForeground = LightForeground
    val DarkGlassForeground = DarkForeground
    fun glassFill(light: Boolean) = if (light) LightGlass.copy(alpha = .70f) else DarkGlass.copy(alpha = .74f)
    // Clear V3 shell, with a local contrast backing rather than a nearly opaque
    // full-width bar. The fallback never blurs or captures private window pixels.
    fun clearGlassFill(light: Boolean) = if (light) LightGlass.copy(alpha = .36f) else DarkGlass.copy(alpha = .42f)
    fun glassControlFill(light: Boolean) = if (light) LightGlass.copy(alpha = .54f) else DarkGlass.copy(alpha = .56f)
    fun selectedGlassFill(light: Boolean) = if (light) LightGlass.copy(alpha = .90f) else DarkBackground.copy(alpha = .90f)
}

private val MobsterLightColors = lightColorScheme(
    primary = MobsterPalette.BrandRed, onPrimary = MobsterPalette.White,
    primaryContainer = MobsterPalette.BrandRed, onPrimaryContainer = MobsterPalette.White,
    secondary = MobsterPalette.BrandRed, onSecondary = MobsterPalette.White,
    secondaryContainer = MobsterPalette.LightGlass, onSecondaryContainer = MobsterPalette.LightForeground,
    tertiary = MobsterPalette.BrandRed, onTertiary = MobsterPalette.White,
    background = MobsterPalette.LightBackground, onBackground = MobsterPalette.LightForeground,
    surface = MobsterPalette.LightBackground, onSurface = MobsterPalette.LightForeground,
    surfaceVariant = MobsterPalette.LightGlass, onSurfaceVariant = Color(0xFF555555),
    outline = MobsterPalette.Black.copy(alpha = .36f),
    outlineVariant = MobsterPalette.Black.copy(alpha = .16f),
    inverseSurface = MobsterPalette.DarkBackground, inverseOnSurface = MobsterPalette.DarkForeground,
    inversePrimary = MobsterPalette.BrandRed,
    error = MobsterPalette.BrandRed, onError = MobsterPalette.White,
    errorContainer = MobsterPalette.BrandRed, onErrorContainer = MobsterPalette.White,
    surfaceDim = MobsterPalette.White, surfaceBright = MobsterPalette.White,
    surfaceContainerLowest = MobsterPalette.White, surfaceContainerLow = MobsterPalette.White,
    surfaceContainer = MobsterPalette.White, surfaceContainerHigh = MobsterPalette.White,
    surfaceContainerHighest = MobsterPalette.LightGlass,
    surfaceTint = MobsterPalette.BrandRed
)

private val MobsterDarkColors = darkColorScheme(
    primary = MobsterPalette.BrandRed, onPrimary = MobsterPalette.White,
    primaryContainer = MobsterPalette.BrandRed, onPrimaryContainer = MobsterPalette.White,
    secondary = MobsterPalette.BrandRed, onSecondary = MobsterPalette.White,
    secondaryContainer = MobsterPalette.DarkGlass, onSecondaryContainer = MobsterPalette.DarkForeground,
    tertiary = MobsterPalette.BrandRed, onTertiary = MobsterPalette.White,
    background = MobsterPalette.DarkBackground, onBackground = MobsterPalette.DarkForeground,
    surface = MobsterPalette.DarkBackground, onSurface = MobsterPalette.DarkForeground,
    surfaceVariant = MobsterPalette.DarkGlass, onSurfaceVariant = Color(0xFFBDBDBD),
    outline = MobsterPalette.White.copy(alpha = .40f),
    outlineVariant = MobsterPalette.White.copy(alpha = .20f),
    inverseSurface = MobsterPalette.LightBackground, inverseOnSurface = MobsterPalette.LightForeground,
    inversePrimary = MobsterPalette.BrandRed,
    error = MobsterPalette.BrandRed, onError = MobsterPalette.White,
    errorContainer = MobsterPalette.BrandRed, onErrorContainer = MobsterPalette.White,
    surfaceDim = MobsterPalette.DarkBackground, surfaceBright = MobsterPalette.DarkBackground,
    surfaceContainerLowest = MobsterPalette.DarkBackground, surfaceContainerLow = MobsterPalette.DarkBackground,
    surfaceContainer = MobsterPalette.DarkBackground, surfaceContainerHigh = MobsterPalette.DarkBackground,
    surfaceContainerHighest = MobsterPalette.DarkGlass,
    surfaceTint = MobsterPalette.BrandRed
)

// Clean sans-serif hierarchy keeps the media-first interface readable at every size.
private val MobsterTypography = Typography().copy(
    displayLarge = TextStyle(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.Bold, fontSize = 38.sp, lineHeight = 44.sp, letterSpacing = (-1.1).sp),
    displayMedium = TextStyle(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.Bold, fontSize = 34.sp, lineHeight = 40.sp, letterSpacing = (-0.9).sp),
    headlineLarge = TextStyle(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.Bold, fontSize = 30.sp, lineHeight = 36.sp, letterSpacing = (-0.55).sp),
    headlineMedium = TextStyle(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.SemiBold, fontSize = 23.sp, lineHeight = 29.sp, letterSpacing = (-0.35).sp),
    headlineSmall = TextStyle(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.SemiBold, fontSize = 20.sp, lineHeight = 26.sp, letterSpacing = (-0.2).sp),
    titleLarge = TextStyle(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.SemiBold, fontSize = 20.sp, lineHeight = 26.sp, letterSpacing = (-0.3).sp),
    titleMedium = TextStyle(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.SemiBold, fontSize = 16.sp, lineHeight = 22.sp),
    titleSmall = TextStyle(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.Medium, fontSize = 14.sp, lineHeight = 20.sp),
    bodyLarge = TextStyle(fontFamily = FontFamily.SansSerif, fontSize = 16.sp, lineHeight = 24.sp),
    bodyMedium = TextStyle(fontFamily = FontFamily.SansSerif, fontSize = 14.sp, lineHeight = 21.sp),
    bodySmall = TextStyle(fontFamily = FontFamily.SansSerif, fontSize = 12.sp, lineHeight = 18.sp),
    labelSmall = TextStyle(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.Medium, fontSize = 11.sp, lineHeight = 15.sp, letterSpacing = 0.45.sp)
)

private val MobsterShapes = Shapes(
    extraSmall = RoundedCornerShape(5.dp),
    small = RoundedCornerShape(8.dp),
    medium = RoundedCornerShape(10.dp),
    large = RoundedCornerShape(14.dp),
    extraLarge = RoundedCornerShape(22.dp)
)

@Composable
fun VidzapTheme(darkMode: Boolean, content: @Composable () -> Unit) {
    val colors = if (darkMode) MobsterDarkColors else MobsterLightColors
    MaterialTheme(colorScheme = colors, typography = MobsterTypography, shapes = MobsterShapes) {
        CompositionLocalProvider(LocalContentColor provides colors.onBackground, content = content)
    }
}


/**
 * Shared theme entry point for secondary Mobster activities. It reads the same
 * persisted System / Light / Dark preference as MainActivity and keeps system
 * bar icon contrast in sync with the resolved appearance.
 */
@Composable
fun MobsterAppTheme(opaqueWindow: Boolean = true, content: @Composable () -> Unit) {
    val context = LocalContext.current
    val systemDarkMode = isSystemInDarkTheme()
    val preferences = remember(context) {
        context.getSharedPreferences("vidzap_settings", android.content.Context.MODE_PRIVATE)
    }
    // Secondary activities can be retained while the main appearance setting
    // changes. Observe the same preference rather than using a stale snapshot.
    var preferenceRevision by remember(preferences) { mutableIntStateOf(0) }
    DisposableEffect(preferences) {
        val listener = SharedPreferences.OnSharedPreferenceChangeListener { _, key ->
            if (key == "theme_mode" || key == "dark_mode" || key == null) preferenceRevision++
        }
        preferences.registerOnSharedPreferenceChangeListener(listener)
        onDispose { preferences.unregisterOnSharedPreferenceChangeListener(listener) }
    }
    val mode = remember(preferences, preferenceRevision, systemDarkMode) {
        MobsterAppearancePolicy.mode(preferences.getString("theme_mode", null),
            if (preferences.contains("dark_mode")) preferences.getBoolean("dark_mode", systemDarkMode) else null)
    }
    val darkMode = MobsterAppearancePolicy.isDark(mode, systemDarkMode)
    val background = if (darkMode) MobsterPalette.DarkBackground else MobsterPalette.LightBackground
    DisposableEffect(context, opaqueWindow, background) {
        if (opaqueWindow) (context as? Activity)?.window?.setBackgroundDrawable(ColorDrawable(background.toArgb()))
        onDispose { }
    }
    SideEffect {
        (context as? Activity)?.window?.let { window ->
            WindowInsetsControllerCompat(window, window.decorView).apply {
                isAppearanceLightStatusBars = !darkMode
                isAppearanceLightNavigationBars = !darkMode
            }
        }
    }

    VidzapTheme(darkMode) {
        // MaterialTheme sets colors but does not paint a canvas. Without an
        // opaque full-size root, visitor profiles used the system window
        // background (white) with Mobster's dark-mode foreground (white).
        // The retained video overlay is deliberately transparent instead.
        if (opaqueWindow) Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
            content()
        } else content()
    }
}
