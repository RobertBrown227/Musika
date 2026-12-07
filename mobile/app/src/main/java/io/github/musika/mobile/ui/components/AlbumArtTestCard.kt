package io.github.musika.mobile.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.R
import io.github.musika.mobile.ui.theme.MusikaTheme

/**
 * Pure-Compose stand-in for album art: no bitmaps, no network. Proves that the
 * Compose graphics stack renders on this toolchain.
 */
@Composable
fun AlbumArtTestCard(
    title: String = stringResource(R.string.test_card_title),
    artist: String = stringResource(R.string.test_card_artist),
    modifier: Modifier = Modifier,
) {
    Card(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(28.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        elevation = CardDefaults.cardElevation(defaultElevation = 2.dp),
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .aspectRatio(1f)
                .clip(RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp))
                .background(
                    Brush.linearGradient(
                        colors = listOf(Color(0xFF0E3B43), Color(0xFF1B7A78), Color(0xFF8E4A73)),
                    ),
                ),
        ) {
            Canvas(modifier = Modifier.fillMaxSize()) {
                val w = size.width
                val h = size.height

                // Low sun behind the water.
                drawCircle(
                    color = Color(0xFFF6C77A).copy(alpha = 0.9f),
                    radius = w * 0.17f,
                    center = Offset(w * 0.70f, h * 0.30f),
                )

                // Concentric ripples radiating from the sun.
                repeat(4) { ring ->
                    drawCircle(
                        color = Color.White.copy(alpha = 0.10f + ring * 0.03f),
                        radius = w * (0.24f + ring * 0.075f),
                        center = Offset(w * 0.70f, h * 0.30f),
                        style = Stroke(width = w * 0.006f),
                    )
                }

                // Three waves across the lower half.
                repeat(3) { index ->
                    val baseY = h * (0.58f + index * 0.11f)
                    val amplitude = h * (0.035f + index * 0.008f)
                    val path = Path().apply {
                        moveTo(0f, baseY)
                        var x = 0f
                        while (x <= w) {
                            val y = baseY + kotlin.math.sin((x / w) * (3.0 + index) * Math.PI)
                                .toFloat() * amplitude
                            lineTo(x, y)
                            x += w / 96f
                        }
                        lineTo(w, h)
                        lineTo(0f, h)
                        close()
                    }
                    drawPath(
                        path = path,
                        color = Color(0xFF0A2A30).copy(alpha = 0.22f + index * 0.14f),
                    )
                }

                // A small paper boat silhouette.
                val boat = Path().apply {
                    moveTo(w * 0.30f, h * 0.60f)
                    lineTo(w * 0.42f, h * 0.60f)
                    lineTo(w * 0.38f, h * 0.645f)
                    lineTo(w * 0.34f, h * 0.645f)
                    close()
                }
                drawPath(path = boat, color = Color.White.copy(alpha = 0.85f))
                drawArc(
                    color = Color.White.copy(alpha = 0.7f),
                    startAngle = 200f,
                    sweepAngle = 140f,
                    useCenter = false,
                    topLeft = Offset(w * 0.315f, h * 0.565f),
                    size = Size(w * 0.09f, h * 0.09f),
                    style = Stroke(width = w * 0.008f),
                )
            }
        }

        Column(
            modifier = Modifier.padding(horizontal = 20.dp, vertical = 18.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Text(text = title, style = MaterialTheme.typography.titleLarge)
            Text(
                text = artist,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@Preview(showBackground = true, widthDp = 360)
@Composable
private fun AlbumArtTestCardPreview() {
    MusikaTheme(dynamicColor = false) {
        Box(modifier = Modifier.padding(24.dp), contentAlignment = Alignment.Center) {
            AlbumArtTestCard()
        }
    }
}
