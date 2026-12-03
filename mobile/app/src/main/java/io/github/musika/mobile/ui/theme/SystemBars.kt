package io.github.musika.mobile.ui.theme

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.os.Build
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.platform.LocalView
import androidx.core.view.WindowCompat

/**
 * Edge-to-edge system bar handling.
 *
 * The window is drawn edge-to-edge (`enableEdgeToEdge` in MainActivity); this
 * effect keeps the status/navigation bar icons readable against the Compose
 * surface for the current theme and turns off the navigation bar scrim on
 * API 29+, where a translucent bar would otherwise double up with the bottom
 * navigation surface.
 *
 * [forceDark] is used by the app shell while a dark full-screen route (Now
 * Playing) is on top, so light icons are kept even in the light theme.
 */
@Composable
fun MusikaSystemBars(forceDark: Boolean = false) {
    val view = LocalView.current
    if (view.isInEditMode) return
    val activity = view.context.findActivity() ?: return
    val dark = forceDark || MaterialTheme.colorScheme.surface.luminance() < 0.45f

    DisposableEffect(activity, view, dark) {
        val controller = WindowCompat.getInsetsController(activity.window, view)
        controller.isAppearanceLightStatusBars = !dark
        controller.isAppearanceLightNavigationBars = !dark
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            activity.window.isNavigationBarContrastEnforced = false
        }
        onDispose { /* no restore: MainActivity owns the window for its lifetime */ }
    }
}

private fun Context.findActivity(): Activity? {
    var context: Context = this
    while (context is ContextWrapper) {
        if (context is Activity) return context
        context = context.baseContext
    }
    return null
}
