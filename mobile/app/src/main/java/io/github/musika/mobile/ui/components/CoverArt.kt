package io.github.musika.mobile.ui.components

import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.layout.ContentScale
import coil.compose.AsyncImage
import io.github.musika.mobile.design.components.ArtworkBackdrop
import java.io.File

/**
 * Real cover when the cached artwork file exists, generated artwork otherwise.
 *
 * Coil decodes on a background dispatcher and the generated fallback is a pure
 * Canvas draw, so neither path blocks the frame.
 */
@Composable
fun CoverArt(
    artPath: String?,
    seed: Int,
    modifier: Modifier = Modifier,
    shape: Shape = MaterialTheme.shapes.large,
    contentDescription: String? = null,
) {
    val file = artPath
        ?.takeIf { it.isNotBlank() }
        ?.let(::File)
        ?.takeIf { it.isFile }
    if (file == null) {
        ArtworkBackdrop(seed = seed, modifier = modifier, shape = shape)
    } else {
        AsyncImage(
            model = file,
            contentDescription = contentDescription,
            contentScale = ContentScale.Crop,
            modifier = modifier.clip(shape),
        )
    }
}
