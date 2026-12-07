package io.github.musika.mobile.ui.theme

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Shapes
import androidx.compose.ui.unit.dp

/**
 * Rounded, friendly shapes: 6dp for small chips, 20dp+ for artwork and the
 * floating mini player. Artwork uses `extraLarge`; Now Playing uses
 * `extraLarge` too so the cover reads as a physical object.
 */
val MusikaShapes = Shapes(
    extraSmall = RoundedCornerShape(6.dp),
    small = RoundedCornerShape(10.dp),
    medium = RoundedCornerShape(16.dp),
    large = RoundedCornerShape(20.dp),
    extraLarge = RoundedCornerShape(28.dp),
)
