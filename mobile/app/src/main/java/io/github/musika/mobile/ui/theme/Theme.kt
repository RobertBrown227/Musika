package io.github.musika.mobile.ui.theme

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext

private val NightScheme = darkColorScheme(
    primary = Color(0xFF7FD6CC),
    secondary = Color(0xFFE7A0C8),
    background = Color(0xFF0D1113),
    surface = Color(0xFF141A1D),
)

private val DayScheme = lightColorScheme(
    primary = Color(0xFF00696A),
    secondary = Color(0xFF8E4A73),
    background = Color(0xFFF6F8F7),
    surface = Color(0xFFFFFFFF),
)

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
        darkTheme -> NightScheme
        else -> DayScheme
    }

    MaterialTheme(colorScheme = scheme, content = content)
}
