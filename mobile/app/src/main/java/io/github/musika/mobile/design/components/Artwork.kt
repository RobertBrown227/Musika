package io.github.musika.mobile.design.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.design.MusikaSpacing
import kotlin.math.sin

/**
 * Deep, saturated palettes for generated artwork placeholders. Every palette is
 * dark enough for white overlaid glyphs/badges in both themes. The artwork is
 * the paper-boat language from the desktop test card, not a generic gradient.
 */
private data class ArtPalette(val top: Color, val bottom: Color, val accent: Color)

private val artworkPalettes = listOf(
    ArtPalette(Color(0xFF0E3B43), Color(0xFF1B7A78), Color(0xFF8E4A73)),
    ArtPalette(Color(0xFF2A1533), Color(0xFF6C2E5D), Color(0xFFC24B8F)),
    ArtPalette(Color(0xFF0B2B33), Color(0xFF1F6F7A), Color(0xFF63C7C0)),
    ArtPalette(Color(0xFF1C1B2E), Color(0xFF3E3A6B), Color(0xFF7B6BD6)),
    ArtPalette(Color(0xFF2B1A12), Color(0xFF7A4A2A), Color(0xFFD9A05B)),
    ArtPalette(Color(0xFF13252B), Color(0xFF2B5D5A), Color(0xFF9AD1C8)),
    ArtPalette(Color(0xFF241018), Color(0xFF5E2437), Color(0xFFC96A6A)),
    ArtPalette(Color(0xFF101B2A), Color(0xFF274B78), Color(0xFF6FA8DC)),
)

/** Deterministic gradient for a stable artwork seed. */
fun artworkBrush(seed: Int): Brush {
    val palette = artworkPalettes[Math.floorMod(seed, artworkPalettes.size)]
    return Brush.linearGradient(
        colors = listOf(palette.top, palette.bottom, palette.accent),
        start = Offset.Zero,
        end = Offset(900f, 1200f),
    )
}

/**
 * A generated cover. Used everywhere real art does not exist yet: album grids,
 * the mini player, playlist mosaics and the Now Playing backdrop.
 *
 * Real artwork will be supplied by Coil in T3.5; this composable stays as the
 * loading/empty state (see `docs/plan-1.6.md` §5: no eager full-library decode).
 */
@Composable
fun ArtworkBackdrop(
    seed: Int,
    modifier: Modifier = Modifier,
    shape: Shape = MaterialTheme.shapes.large,
    showMotif: Boolean = true,
    content: @Composable BoxScope.() -> Unit = {},
) {
    val palette = artworkPalettes[Math.floorMod(seed, artworkPalettes.size)]
    Box(
        modifier = modifier
            .clip(shape)
            .background(artworkBrush(seed)),
    ) {
        if (showMotif) {
            Canvas(modifier = Modifier.matchParentSize()) {
                val w = size.width
                val h = size.height

                // Low sun.
                drawCircle(
                    color = Color(0xFFF6C77A).copy(alpha = 0.55f),
                    radius = w * 0.17f,
                    center = Offset(w * 0.70f, h * 0.30f),
                )
                repeat(3) { ring ->
                    drawCircle(
                        color = Color.White.copy(alpha = 0.09f + ring * 0.03f),
                        radius = w * (0.23f + ring * 0.08f),
                        center = Offset(w * 0.70f, h * 0.30f),
                        style = Stroke(width = w * 0.006f),
                    )
                }

                // Three wave bands, echoing the desktop placeholder.
                repeat(3) { index ->
                    val baseY = h * (0.60f + index * 0.10f)
                    val amplitude = h * (0.03f + index * 0.007f)
                    val path = Path().apply {
                        moveTo(0f, baseY)
                        var x = 0f
                        while (x <= w) {
                            val y = baseY + sin((x / w) * (3.0 + index) * Math.PI)
                                .toFloat() * amplitude
                            lineTo(x, y)
                            x += w / 72f
                        }
                        lineTo(w, h)
                        lineTo(0f, h)
                        close()
                    }
                    drawPath(
                        path = path,
                        color = palette.top.copy(alpha = 0.24f + index * 0.14f),
                    )
                }

                // Faint diagonal gloss so small tiles still read as objects.
                drawLine(
                    color = Color.White.copy(alpha = 0.07f),
                    start = Offset(w * 0.08f, h),
                    end = Offset(w * 0.62f, 0f),
                    strokeWidth = w * 0.03f,
                )
            }
        }
        content()
    }
}

/**
 * Grid tile: cover, title and subtitle. The whole tile is one touch target and
 * exposes its label to TalkBack; the artwork itself is decorative.
 */
@Composable
fun ArtworkCard(
    title: String,
    subtitle: String,
    seed: Int,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    badge: String? = null,
    shape: Shape = MaterialTheme.shapes.large,
) {
    Column(
        modifier = modifier
            .fillMaxWidth()
            .clip(shape)
            .clickable(onClickLabel = title, onClick = onClick)
            .semantics(mergeDescendants = true) {
                contentDescription = "$title, $subtitle"
            },
        verticalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
    ) {
        ArtworkBackdrop(
            seed = seed,
            modifier = Modifier
                .fillMaxWidth()
                .aspectRatio(1f),
            shape = shape,
        ) {
            if (badge != null) {
                Surface(
                    modifier = Modifier
                        .align(Alignment.TopStart)
                        .padding(MusikaSpacing.sm),
                    shape = CircleShape,
                    color = Color.Black.copy(alpha = 0.45f),
                ) {
                    Text(
                        text = badge,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                        style = MaterialTheme.typography.labelSmall,
                        color = Color.White,
                    )
                }
            }
        }
        Text(
            text = title,
            style = MaterialTheme.typography.titleMedium,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Text(
            text = subtitle,
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.widthIn(max = 240.dp),
        )
    }
}

/** Small rounded cover used inside rows; no label, purely decorative. */
@Composable
fun MiniArtwork(
    seed: Int,
    modifier: Modifier = Modifier,
    size: androidx.compose.ui.unit.Dp = 48.dp,
    artPath: String? = null,
) {
    val file = artPath?.takeIf { it.isNotBlank() }?.let { java.io.File(it) }?.takeIf { it.isFile }
    if (file == null) {
        ArtworkBackdrop(
            seed = seed,
            modifier = modifier.size(size),
            shape = MaterialTheme.shapes.small,
        )
    } else {
        // The record's own cover: a list of songs without covers reads as
        // placeholder art even when the files are right there.
        coil.compose.AsyncImage(
            model = file,
            contentDescription = null,
            contentScale = androidx.compose.ui.layout.ContentScale.Crop,
            modifier = modifier
                .size(size)
                .clip(MaterialTheme.shapes.small),
        )
    }
}
