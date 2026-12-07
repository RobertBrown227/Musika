package io.github.musika.mobile.ui.components

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.design.MusikaSizes
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.rememberArtColors
import io.github.musika.mobile.playback.PlaybackUiState

/**
 * The persistent mini player content. The shell provides the floating surface;
 * this row provides cover, title/artist, play/pause and next.
 */
@Composable
fun MiniPlayer(
    state: PlaybackUiState,
    artPath: String? = null,
    onOpen: () -> Unit,
    onToggle: () -> Unit,
    onNext: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val cover = artPath ?: state.artworkUri?.path
    val colors = rememberArtColors(cover)
    val progress = if (state.durationMs > 0) {
        (state.positionMs.toFloat() / state.durationMs.toFloat()).coerceIn(0f, 1f)
    } else {
        0f
    }
    Column(modifier = modifier) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = MusikaSizes.miniPlayer)
                .clickable(onClickLabel = "Open now playing", onClick = onOpen)
                .padding(horizontal = MusikaSpacing.md, vertical = MusikaSpacing.sm)
                .semantics(mergeDescendants = false) { },
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
        ) {
            CoverArt(
                artPath = cover,
                seed = state.currentMediaId?.hashCode() ?: 0,
                modifier = Modifier.size(MusikaSizes.artworkSmall),
                shape = MaterialTheme.shapes.small,
            )
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = state.title ?: "Nothing playing",
                    style = MaterialTheme.typography.titleSmall,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = state.artist ?: "",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            IconButton(onClick = onToggle) {
                Icon(
                    imageVector = if (state.isPlaying) Icons.Filled.Pause else Icons.Filled.PlayArrow,
                    contentDescription = if (state.isPlaying) "Pause" else "Play",
                )
            }
            IconButton(onClick = onNext, enabled = state.hasNext) {
                Icon(Icons.Filled.SkipNext, contentDescription = "Next track")
            }
        }
        // Position is the only state the bar shows; it sits on the bottom edge so
        // it reads as a track edge, not another card.
        LinearProgressIndicator(
            progress = { progress },
            modifier = Modifier
                .fillMaxWidth()
                .height(2.dp),
            color = colors.accent,
            trackColor = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.08f),
            gapSize = 0.dp,
            drawStopIndicator = {},
        )
    }
}
