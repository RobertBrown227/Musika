package io.github.musika.mobile.design

import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember

/**
 * Press feedback for large touch surfaces.
 *
 * Cards and tiles are big targets with no ripple worth seeing, so they answer a
 * press by compressing slightly. The spring returns to rest, which reads as
 * "this is a thing" rather than a colour flash. Small controls keep the
 * platform ripple; this is only for surfaces that carry artwork.
 */
@Composable
fun rememberPressScale(
    scaleDown: Float = 0.965f,
): Pair<MutableInteractionSource, Float> {
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (pressed) scaleDown else 1f,
        animationSpec = spring(
            dampingRatio = 0.62f,
            stiffness = Spring.StiffnessMediumLow,
        ),
        label = "pressScale",
    )
    return interaction to scale
}
