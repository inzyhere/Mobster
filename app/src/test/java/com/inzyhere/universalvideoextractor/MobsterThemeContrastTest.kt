package com.inzyhere.universalvideoextractor

import android.app.Application
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.test.junit4.createComposeRule
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class MobsterThemeContrastTest {
    @get:Rule val compose = createComposeRule()

    @Test fun rootBackgroundForegroundTracksThemeAndSurfacesRetainOwnRoles() {
        val darkMode = mutableStateOf(true)
        var inherited = Color.Unspecified
        var background = Color.Unspecified
        var inverse = Color.Unspecified
        var inverseExpected = Color.Unspecified
        compose.setContent {
            VidzapTheme(darkMode.value) {
                val scheme = MaterialTheme.colorScheme
                Column(Modifier.background(scheme.background)) {
                    val foreground = LocalContentColor.current
                    SideEffect {
                        inherited = foreground
                        background = scheme.background
                    }
                    Surface(color = scheme.inverseSurface) {
                        val inverseForeground = LocalContentColor.current
                        SideEffect { inverse = inverseForeground; inverseExpected = scheme.inverseOnSurface }
                    }
                }
            }
        }
        compose.runOnIdle {
            assertEquals(MobsterPalette.DarkBackground, background)
            assertEquals(MobsterPalette.DarkForeground, inherited)
            assertEquals(inverseExpected, inverse)
            darkMode.value = false
        }
        compose.runOnIdle {
            assertEquals(MobsterPalette.LightBackground, background)
            assertEquals(MobsterPalette.LightForeground, inherited)
            assertEquals(inverseExpected, inverse)
        }
    }
}
