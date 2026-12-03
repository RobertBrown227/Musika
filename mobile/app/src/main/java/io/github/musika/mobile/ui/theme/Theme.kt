package io.github.musika.mobile.ui.theme

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalContext
import io.github.musika.mobile.design.LocalMusikaMotion
import io.github.musika.mobile.design.rememberMusikaMotion

/**
 * Musika Mobile theme.
 *
 * - Material 3 colour schemes, light and dark.
 * - Dynamic colour from the wallpaper on API 31+, with a designed cyan/magenta
 *   fallback that is used on older devices and when the user turns dynamic
 *   colour off (Settings lands in a later ticket).
 * - Expressive typography, shapes and motion tokens.
 * - Edge-to-edge is enabled by [MainActivity][io.github.musika.mobile.MainActivity];
 *   this theme only synchronises the system bar icon appearance.
 */
@Composable
fun MusikaTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    dynamicColor: Boolean = true,
    content: @Composable () -> Unit,
) {
    val context = LocalContext.current
    val scheme = when {
        dynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S ->
            if (darkTheme) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)

        darkTheme -> MusikaDarkScheme
        else -> MusikaLightScheme
    }
    val motion = rememberMusikaMotion()

    CompositionLocalProvider(LocalMusikaMotion provides motion) {
        MaterialTheme(
            colorScheme = scheme,
            typography = MusikaTypography,
            shapes = MusikaShapes,
        ) {
            // System bar icon appearance is applied by the app shell, which
            // knows when a dark full-screen route (Now Playing) is on top.
            content()
        }
    }
}
