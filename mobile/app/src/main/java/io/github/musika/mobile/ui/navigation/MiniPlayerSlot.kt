package io.github.musika.mobile.ui.navigation

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.design.MusikaSpacing

/**
 * Seam for the persistent mini player that sits above the bottom bar.
 *
 * The shell owns placement, insets and the floating surface; T3.4/T3.5 supply
 * real playback state through `content`. The placeholder currently lives in
 * `ui/placeholders/MiniPlayerPlaceholder.kt`. When there is no current track,
 * callers should omit the slot entirely rather than render an empty surface.
 */
@Composable
fun MiniPlayerSlot(
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit,
) {
    Surface(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = MusikaSpacing.sm, vertical = MusikaSpacing.xs),
        shape = MaterialTheme.shapes.large,
        color = MaterialTheme.colorScheme.surfaceContainerHigh,
        tonalElevation = 3.dp,
        shadowElevation = 2.dp,
    ) {
        content()
    }
}
