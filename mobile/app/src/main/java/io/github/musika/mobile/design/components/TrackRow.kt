package io.github.musika.mobile.design.components

import androidx.compose.foundation.gestures.detectDragGesturesAfterLongPress
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.GraphicEq
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.R
import io.github.musika.mobile.design.MusikaSizes
import io.github.musika.mobile.design.MusikaSpacing

/**
 * A song row: 48dp generated cover, title/artist, duration and a play button.
 *
 * The active row swaps the play glyph for an equaliser and adds a spoken
 * "Now playing" description, so playback state is never conveyed by colour
 * alone. Play/row are separate touch targets, both at least 48dp.
 */
@Composable
fun TrackRow(
    title: String,
    artist: String,
    durationLabel: String,
    seed: Int,
    modifier: Modifier = Modifier,
    artPath: String? = null,
    queueTrack: io.github.musika.mobile.playback.PlaybackTrack? = null,
    queueSource: io.github.musika.mobile.data.TrackEntity? = null,
    playing: Boolean = false,
    onClick: () -> Unit = {},
    onPlay: () -> Unit = {},
) {
    val peek = io.github.musika.mobile.ui.queue.LocalQueuePeek.current
    var origin by remember { mutableStateOf(Offset.Zero) }
    Row(
        modifier = modifier
            .onGloballyPositioned { coords ->
                origin = coords.positionInRoot()
            }
            .pointerInput(queueTrack, peek) {
                val state = peek
                val track = queueTrack
                if (state == null || track == null) return@pointerInput
                detectDragGesturesAfterLongPress(
                    onDragStart = { offset ->
                        state.beginDrag(track, queueSource, origin.x + offset.x, origin.y + offset.y)
                    },
                    onDrag = { change, amount ->
                        change.consume()
                        state.dragBy(amount.x, amount.y)
                    },
                    onDragEnd = { state.endDrag() },
                    onDragCancel = { state.endDrag() },
                )
            }
            .fillMaxWidth()
            .heightIn(min = MusikaSizes.minTouchTarget)
            .clip(MaterialTheme.shapes.medium)
            .clickable(onClickLabel = title, onClick = onClick)
            .padding(horizontal = MusikaSpacing.sm, vertical = MusikaSpacing.xs),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
    ) {
        MiniArtwork(seed = seed, size = MusikaSizes.artworkSmall, artPath = artPath)
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = title,
                style = MaterialTheme.typography.titleMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = artist,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        if (playing) {
            Icon(
                imageVector = Icons.Filled.GraphicEq,
                contentDescription = stringResource(R.string.cd_now_playing),
                tint = MaterialTheme.colorScheme.primary,
                modifier = Modifier.size(18.dp),
            )
        }
        Spacer(modifier = Modifier.width(2.dp))
        Text(
            text = durationLabel,
            style = MaterialTheme.typography.labelMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        IconButton(onClick = onPlay) {
            Icon(
                imageVector = if (playing) Icons.Filled.Pause else Icons.Filled.PlayArrow,
                contentDescription = stringResource(
                    if (playing) R.string.cd_pause else R.string.cd_play,
                ),
            )
        }
    }
}
