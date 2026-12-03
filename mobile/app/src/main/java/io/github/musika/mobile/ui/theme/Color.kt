package io.github.musika.mobile.ui.theme

import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.ui.graphics.Color

/** Brand anchors. The designed schemes below are derived from these hues. */
val MusikaCyan = Color(0xFF00B8B3)
val MusikaMagenta = Color(0xFFC24B8F)
val MusikaGold = Color(0xFFE3B341)

/**
 * Designed light scheme: cool paper surfaces with a deep teal primary and a
 * magenta secondary. Used when dynamic colour is unavailable or switched off.
 */
internal val MusikaLightScheme = lightColorScheme(
    primary = Color(0xFF00696B),
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFF9CF2EF),
    onPrimaryContainer = Color(0xFF002020),
    inversePrimary = Color(0xFF4FDAD6),
    secondary = Color(0xFF8B3E6B),
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = Color(0xFFFFD8E9),
    onSecondaryContainer = Color(0xFF3B0527),
    tertiary = Color(0xFF735C00),
    onTertiary = Color(0xFFFFFFFF),
    tertiaryContainer = Color(0xFFFFE08C),
    onTertiaryContainer = Color(0xFF241A00),
    error = Color(0xFFBA1A1A),
    onError = Color(0xFFFFFFFF),
    errorContainer = Color(0xFFFFDAD6),
    onErrorContainer = Color(0xFF410002),
    background = Color(0xFFF6FAF9),
    onBackground = Color(0xFF171D1D),
    surface = Color(0xFFF6FAF9),
    onSurface = Color(0xFF171D1D),
    surfaceVariant = Color(0xFFDAE5E3),
    onSurfaceVariant = Color(0xFF3F4948),
    surfaceTint = Color(0xFF00696B),
    inverseSurface = Color(0xFF2B3231),
    inverseOnSurface = Color(0xFFECF2F1),
    outline = Color(0xFF6F7978),
    outlineVariant = Color(0xFFBEC9C7),
    scrim = Color(0xFF000000),
    surfaceBright = Color(0xFFF6FAF9),
    surfaceDim = Color(0xFFD6DBDA),
    surfaceContainerLowest = Color(0xFFFFFFFF),
    surfaceContainerLow = Color(0xFFF0F5F4),
    surfaceContainer = Color(0xFFEAF0EF),
    surfaceContainerHigh = Color(0xFFE4EAE9),
    surfaceContainerHighest = Color(0xFFDEE4E3),
)

/**
 * Designed dark scheme: near-black teal-tinted surfaces, bright cyan primary
 * and a soft magenta secondary. The paper-boat artwork palette reads well
 * against these surfaces in both themes.
 */
internal val MusikaDarkScheme = darkColorScheme(
    primary = Color(0xFF4FDAD6),
    onPrimary = Color(0xFF003735),
    primaryContainer = Color(0xFF004F4F),
    onPrimaryContainer = Color(0xFF6FF7F3),
    inversePrimary = Color(0xFF00696B),
    secondary = Color(0xFFFFAFD3),
    onSecondary = Color(0xFF54113A),
    secondaryContainer = Color(0xFF6F2852),
    onSecondaryContainer = Color(0xFFFFD8E9),
    tertiary = Color(0xFFE9C349),
    onTertiary = Color(0xFF3F2E00),
    tertiaryContainer = Color(0xFF5A4300),
    onTertiaryContainer = Color(0xFFFFE08C),
    error = Color(0xFFFFB4AB),
    onError = Color(0xFF690005),
    errorContainer = Color(0xFF93000A),
    onErrorContainer = Color(0xFFFFDAD6),
    background = Color(0xFF0C1212),
    onBackground = Color(0xFFDEE4E3),
    surface = Color(0xFF0C1212),
    onSurface = Color(0xFFDEE4E3),
    surfaceVariant = Color(0xFF3F4948),
    onSurfaceVariant = Color(0xFFBEC9C7),
    surfaceTint = Color(0xFF4FDAD6),
    inverseSurface = Color(0xFFDEE4E3),
    inverseOnSurface = Color(0xFF2B3231),
    outline = Color(0xFF899392),
    outlineVariant = Color(0xFF3F4948),
    scrim = Color(0xFF000000),
    surfaceBright = Color(0xFF323938),
    surfaceDim = Color(0xFF0C1212),
    surfaceContainerLowest = Color(0xFF070C0C),
    surfaceContainerLow = Color(0xFF141B1B),
    surfaceContainer = Color(0xFF181F1F),
    surfaceContainerHigh = Color(0xFF232A2A),
    surfaceContainerHighest = Color(0xFF2E3535),
)
