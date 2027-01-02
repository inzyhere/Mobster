package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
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
 * Light: white canvas/surfaces, black content, Mobster red accent.
 * Dark: black canvas/surfaces, white content, the same red accent.
 * Neutral contrast colors are centralized here; keep brand red as the only accent.
 */
internal object MobsterPalette {
    val BrandRed = Color(0xFFE5092A)
    val Black = Color(0xFF000000)
    val White = Color(0xFFFFFFFF)
    val LightBackground = White
    val LightForeground = Black
    val DarkBackground = Black
    val DarkForeground = White
    // Compatibility tokens used only by the preserved newer callers.
    val LightGlass = LightBackground
    val DarkGlass = DarkBackground
    val LightGlassForeground = LightForeground
    val DarkGlassForeground = DarkForeground
    fun glassFill(light: Boolean) = if (light) LightGlass.copy(alpha = .70f) else DarkGlass.copy(alpha = .74f)
    fun clearGlassFill(light: Boolean) = if (light) LightGlass.copy(alpha = .36f) else DarkGlass.copy(alpha = .42f)
    fun glassControlFill(light: Boolean) = if (light) LightGlass.copy(alpha = .54f) else DarkGlass.copy(alpha = .56f)
    fun selectedGlassFill(light: Boolean) = if (light) LightGlass.copy(alpha = .90f) else DarkGlass.copy(alpha = .90f)
}

private val MobsterLightColors = lightColorScheme(
    primary = MobsterPalette.BrandRed, onPrimary = MobsterPalette.White,
    primaryContainer = MobsterPalette.BrandRed, onPrimaryContainer = MobsterPalette.White,
    secondary = MobsterPalette.BrandRed, onSecondary = MobsterPalette.White,
    secondaryContainer = MobsterPalette.White, onSecondaryContainer = MobsterPalette.Black,
    tertiary = MobsterPalette.BrandRed, onTertiary = MobsterPalette.White,
    background = MobsterPalette.LightBackground, onBackground = MobsterPalette.LightForeground,
    surface = MobsterPalette.White, onSurface = MobsterPalette.Black,
    surfaceVariant = Color(0xFFF2F2F2), onSurfaceVariant = Color(0xFF555555),
    outline = MobsterPalette.Black.copy(alpha = .36f),
    outlineVariant = MobsterPalette.Black.copy(alpha = .16f),
    inverseSurface = MobsterPalette.Black, inverseOnSurface = MobsterPalette.White,
    inversePrimary = MobsterPalette.BrandRed,
    error = MobsterPalette.BrandRed, onError = MobsterPalette.White,
    errorContainer = MobsterPalette.BrandRed, onErrorContainer = MobsterPalette.White,
    surfaceDim = MobsterPalette.White, surfaceBright = MobsterPalette.White,
    surfaceContainerLowest = MobsterPalette.White, surfaceContainerLow = MobsterPalette.White,
    surfaceContainer = MobsterPalette.White, surfaceContainerHigh = MobsterPalette.White,
    surfaceContainerHighest = MobsterPalette.White,
    surfaceTint = MobsterPalette.BrandRed
)

private val MobsterDarkColors = darkColorScheme(
    primary = MobsterPalette.BrandRed, onPrimary = MobsterPalette.White,
    primaryContainer = MobsterPalette.BrandRed, onPrimaryContainer = MobsterPalette.White,
    secondary = MobsterPalette.BrandRed, onSecondary = MobsterPalette.White,
    secondaryContainer = MobsterPalette.Black, onSecondaryContainer = MobsterPalette.White,
    tertiary = MobsterPalette.BrandRed, onTertiary = MobsterPalette.White,
    background = MobsterPalette.DarkBackground, onBackground = MobsterPalette.DarkForeground,
    surface = MobsterPalette.Black, onSurface = MobsterPalette.White,
    surfaceVariant = Color(0xFF202020), onSurfaceVariant = Color(0xFFBDBDBD),
    outline = MobsterPalette.White.copy(alpha = .40f),
    outlineVariant = MobsterPalette.White.copy(alpha = .20f),
    inverseSurface = MobsterPalette.White, inverseOnSurface = MobsterPalette.Black,
    inversePrimary = MobsterPalette.BrandRed,
    error = MobsterPalette.BrandRed, onError = MobsterPalette.White,
    errorContainer = MobsterPalette.BrandRed, onErrorContainer = MobsterPalette.White,
    surfaceDim = MobsterPalette.Black, surfaceBright = MobsterPalette.Black,
    surfaceContainerLowest = MobsterPalette.Black, surfaceContainerLow = MobsterPalette.Black,
    surfaceContainer = MobsterPalette.Black, surfaceContainerHigh = MobsterPalette.Black,
    surfaceContainerHighest = MobsterPalette.Black,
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
    MaterialTheme(
        colorScheme = if (darkMode) MobsterDarkColors else MobsterLightColors,
        typography = MobsterTypography,
        shapes = MobsterShapes,
        content = content
    )
}


/**
 * Shared theme entry point for secondary Mobster activities. It reads the same
 * persisted System / Light / Dark preference as MainActivity and keeps system
 * bar icon contrast in sync with the resolved appearance.
 */
@Composable
fun MobsterAppTheme(content: @Composable () -> Unit) {
    val context = LocalContext.current
    val systemDarkMode = isSystemInDarkTheme()
    val preferences = remember(context) {
        context.getSharedPreferences("vidzap_settings", android.content.Context.MODE_PRIVATE)
    }
    val storedMode = preferences.getString("theme_mode", null)
    val darkMode = when (storedMode) {
        "dark" -> true
        "light" -> false
        "system" -> systemDarkMode
        else -> if (preferences.contains("dark_mode")) {
            preferences.getBoolean("dark_mode", systemDarkMode)
        } else {
            systemDarkMode
        }
    }

    SideEffect {
        (context as? Activity)?.window?.let { window ->
            WindowInsetsControllerCompat(window, window.decorView).apply {
                isAppearanceLightStatusBars = !darkMode
                isAppearanceLightNavigationBars = !darkMode
            }
        }
    }

    VidzapTheme(darkMode, content)
}
