package io.github.musika.mobile.design.components

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Shape
import io.github.musika.mobile.design.LocalMusikaMotion

/**
 * Animated skeleton brush for paging/artwork placeholders.
 *
 * Returns a flat brush when Reduce motion is on so nothing pulses forever.
 */
@Composable
fun rememberShimmerBrush(): Brush {
    val motion = LocalMusikaMotion.current
    val base = MaterialTheme.colorScheme.surfaceContainerHigh
    val highlight = MaterialTheme.colorScheme.surfaceContainerHighest

    if (motion.reduceMotion) {
        return Brush.linearGradient(listOf(base, base))
    }

    val transition = rememberInfiniteTransition(label = "shimmer")
    val progress by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1300, easing = LinearEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "shimmerProgress",
    )
    val offset = progress * 900f
    return Brush.linearGradient(
        colors = listOf(base, highlight, base),
        start = Offset(offset - 450f, 0f),
        end = Offset(offset + 450f, 450f),
    )
}

/** A single shimmering block; use in grids, lists and detail headers. */
@Composable
fun ShimmerBox(
    modifier: Modifier = Modifier,
    shape: Shape = MaterialTheme.shapes.medium,
) {
    Box(modifier = modifier.clip(shape).background(rememberShimmerBrush()))
}
