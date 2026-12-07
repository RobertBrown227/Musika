package io.github.musika.mobile.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import io.github.musika.mobile.design.LocalMusikaMotion
import io.github.musika.mobile.design.rememberMusikaMotion

/**
 * Musika Mobile theme.
 *
 * - Material 3 colour schemes, light and dark.
 * - No wallpaper dynamic colour: each screen's accent comes from the artwork on
 *   it (see [io.github.musika.mobile.design.ArtPalette]), so a system tint would
 *   only compete with the record. The schemes here are the neutral base plus the
 *   cyan/magenta brand fallback for screens with no art.
 * - Expressive typography, shapes and motion tokens.
 * - Edge-to-edge is enabled by [MainActivity][io.github.musika.mobile.MainActivity];
 *   this theme only synchronises the system bar icon appearance.
 */
@Composable
@Suppress("UNUSED_PARAMETER")
fun MusikaTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    dynamicColor: Boolean = false,
    content: @Composable () -> Unit,
) {
    val scheme = if (darkTheme) MusikaDarkScheme else MusikaLightScheme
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
