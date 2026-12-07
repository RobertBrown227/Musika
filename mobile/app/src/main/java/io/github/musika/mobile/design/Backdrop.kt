package io.github.musika.mobile.design

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color

/**
 * The page background for a screen that belongs to one record.
 *
 * A single vertical gradient runs from the artwork's own deep colour at the top
 * to the neutral base, so the screen reads as "about this album" while body text
 * stays on near-black. It is the only decorative surface in the app; cards,
 * rows and controls stay flat on it.
 *
 * The colour animates between records on track change, which is what tells the
 * user the page has moved on.
 */
@Composable
fun ArtBackdrop(
    artPath: String?,
    modifier: Modifier = Modifier,
    topAlpha: Float = 0.66f,
    content: @Composable BoxScope.() -> Unit,
) {
    val colors = rememberArtColors(artPath)
    val deep by animateColorAsState(
        targetValue = colors.accentDeep,
        animationSpec = tween(durationMillis = 650),
        label = "artDeep",
    )
    Box(
        modifier = modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background),
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(
                    Brush.verticalGradient(
                        0.0f to deep.copy(alpha = topAlpha),
                        0.34f to deep.copy(alpha = topAlpha * 0.36f),
                        0.62f to Color.Transparent,
                    ),
                ),
        )
        content()
    }
}
