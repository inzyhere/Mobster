package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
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

// Palette 01 — warm editorial: parchment, espresso, charcoal and restrained brass.
private val Brass = Color(0xFF9B753B)
private val BrassDeep = Color(0xFF765323)
private val Oxblood = Color(0xFF8E4038)

private val LightCanvas = Color(0xFFF4F0E7)
private val LightSurface = Color(0xFFECE6DA)
private val LightRaised = Color(0xFFFAF7F0)
private val LightInk = Color(0xFF2B251F)
private val LightMuted = Color(0xFF756B60)

private val DarkCanvas = Color(0xFF171614)
private val DarkSurface = Color(0xFF211F1B)
private val DarkRaised = Color(0xFF2A2722)
private val DarkInk = Color(0xFFF2EDE3)
private val DarkMuted = Color(0xFFB7AA98)

private val MobsterLightColors = lightColorScheme(
    primary = BrassDeep, onPrimary = Color.White,
    primaryContainer = Color(0xFFE7D9BE), onPrimaryContainer = Color(0xFF382A17),
    secondary = Oxblood, onSecondary = Color.White,
    secondaryContainer = Color(0xFFF0DDD7), onSecondaryContainer = Color(0xFF48231F),
    tertiary = Brass,
    background = LightCanvas, onBackground = LightInk,
    surface = LightRaised, onSurface = LightInk,
    surfaceVariant = LightSurface, onSurfaceVariant = LightMuted,
    outline = Color(0x33756B60), outlineVariant = Color(0x1F756B60),
    inverseSurface = LightInk, inverseOnSurface = LightCanvas, inversePrimary = Color(0xFFD9BD8C)
)

private val MobsterDarkColors = darkColorScheme(
    primary = Color(0xFFD0AD72), onPrimary = Color(0xFF2D2110),
    primaryContainer = Color(0xFF514027), onPrimaryContainer = Color(0xFFF0DDBB),
    secondary = Color(0xFFD29A8E), onSecondary = Color(0xFF321B18),
    secondaryContainer = Color(0xFF49302B), onSecondaryContainer = Color(0xFFF3DCD5),
    tertiary = Color(0xFFD0AD72),
    background = DarkCanvas, onBackground = DarkInk,
    surface = DarkSurface, onSurface = DarkInk,
    surfaceVariant = DarkRaised, onSurfaceVariant = DarkMuted,
    outline = Color(0x407F7669), outlineVariant = Color(0x267F7669),
    inverseSurface = DarkInk, inverseOnSurface = DarkCanvas, inversePrimary = BrassDeep
)

// Restrained serif display moments; clear sans-serif for reading and controls.
private val MobsterTypography = Typography().copy(
    displayLarge = TextStyle(fontFamily = FontFamily.Serif, fontWeight = FontWeight.Bold, fontSize = 38.sp, lineHeight = 44.sp, letterSpacing = (-1.1).sp),
    displayMedium = TextStyle(fontFamily = FontFamily.Serif, fontWeight = FontWeight.Bold, fontSize = 34.sp, lineHeight = 40.sp, letterSpacing = (-0.9).sp),
    headlineLarge = TextStyle(fontFamily = FontFamily.Serif, fontWeight = FontWeight.Bold, fontSize = 30.sp, lineHeight = 36.sp, letterSpacing = (-0.55).sp),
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
    extraSmall = RoundedCornerShape(8.dp),
    small = RoundedCornerShape(12.dp),
    medium = RoundedCornerShape(16.dp),
    large = RoundedCornerShape(22.dp),
    extraLarge = RoundedCornerShape(28.dp)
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
