package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private val Paper = Color(0xFFFFFFFF)
private val Porcelain = Color(0xFFFFFFFF)
private val Parchment = Color(0xFFE7DFD2)
private val Taupe = Color(0xFF8A7864)
private val Brass = Color(0xFFA58B62)
private val Espresso = Color(0xFF302C27)
private val MutedInk = Color(0xFF71685D)

private val Night = Color(0xFF000000)
private val NightSurface = Color(0xFF111111)
private val NightRaised = Color(0xFF302D27)
private val Champagne = Color(0xFFC2A77E)
private val NightText = Color(0xFFE9E3D7)
private val NightMuted = Color(0xFFB0A797)

private val VidzapLightColors = lightColorScheme(
    primary = Taupe,
    onPrimary = Color.White,
    primaryContainer = Parchment,
    onPrimaryContainer = Espresso,
    secondary = Brass,
    onSecondary = Espresso,
    secondaryContainer = Color(0xFFE9DFCE),
    onSecondaryContainer = Espresso,
    tertiary = Color(0xFF777B60),
    background = Paper,
    onBackground = Espresso,
    surface = Porcelain,
    onSurface = Espresso,
    surfaceVariant = Parchment,
    onSurfaceVariant = MutedInk,
    outline = Color(0xFFCFC4B4),
    outlineVariant = Color(0xFFE2D9CC),
    inverseSurface = Espresso,
    inverseOnSurface = Paper,
    inversePrimary = Color(0xFFD7C2A0)
)

private val VidzapDarkColors = darkColorScheme(
    primary = Champagne,
    onPrimary = Night,
    primaryContainer = Color(0xFF494033),
    onPrimaryContainer = NightText,
    secondary = Color(0xFFA69A7E),
    onSecondary = Night,
    secondaryContainer = Color(0xFF3A352C),
    onSecondaryContainer = NightText,
    tertiary = Color(0xFF9EA184),
    background = Night,
    onBackground = NightText,
    surface = NightSurface,
    onSurface = NightText,
    surfaceVariant = NightRaised,
    onSurfaceVariant = NightMuted,
    outline = Color(0xFF5D5549),
    outlineVariant = Color(0xFF403B33),
    inverseSurface = NightText,
    inverseOnSurface = Night,
    inversePrimary = Taupe
)

private val VidzapTypography = Typography().copy(
    displayLarge = TextStyle(fontFamily = FontFamily.Serif, fontWeight = FontWeight.Normal, fontSize = 42.sp, lineHeight = 48.sp, letterSpacing = (-1.1).sp),
    displayMedium = TextStyle(fontFamily = FontFamily.Serif, fontWeight = FontWeight.Normal, fontSize = 36.sp, lineHeight = 42.sp, letterSpacing = (-0.7).sp),
    headlineLarge = TextStyle(fontFamily = FontFamily.Serif, fontWeight = FontWeight.Normal, fontSize = 32.sp, lineHeight = 38.sp, letterSpacing = (-0.45).sp),
    headlineMedium = TextStyle(fontFamily = FontFamily.Serif, fontWeight = FontWeight.Normal, fontSize = 27.sp, lineHeight = 33.sp, letterSpacing = (-0.25).sp),
    headlineSmall = TextStyle(fontFamily = FontFamily.Serif, fontWeight = FontWeight.Normal, fontSize = 23.sp, lineHeight = 29.sp),
    titleLarge = TextStyle(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.SemiBold, fontSize = 20.sp, lineHeight = 26.sp, letterSpacing = (-0.2).sp),
    titleMedium = TextStyle(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.SemiBold, fontSize = 16.sp, lineHeight = 22.sp),
    bodyLarge = TextStyle(fontFamily = FontFamily.SansSerif, fontSize = 16.sp, lineHeight = 24.sp),
    bodyMedium = TextStyle(fontFamily = FontFamily.SansSerif, fontSize = 14.sp, lineHeight = 21.sp),
    labelSmall = TextStyle(fontFamily = FontFamily.SansSerif, fontWeight = FontWeight.Medium, fontSize = 11.sp, letterSpacing = 0.35.sp)
)

private val VidzapShapes = Shapes(
    extraSmall = RoundedCornerShape(10.dp),
    small = RoundedCornerShape(14.dp),
    medium = RoundedCornerShape(18.dp),
    large = RoundedCornerShape(24.dp),
    extraLarge = RoundedCornerShape(30.dp)
)

@Composable
fun VidzapTheme(darkMode: Boolean, content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = if (darkMode) VidzapDarkColors else VidzapLightColors,
        typography = VidzapTypography,
        shapes = VidzapShapes,
        content = content
    )
}
