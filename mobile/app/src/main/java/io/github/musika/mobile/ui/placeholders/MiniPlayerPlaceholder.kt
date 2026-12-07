package io.github.musika.mobile.ui.placeholders

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.R
import io.github.musika.mobile.design.MusikaSizes
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.components.MiniArtwork
import io.github.musika.mobile.design.rememberMusikaHaptics

/**
 * Mini player content for [io.github.musika.mobile.ui.navigation.MiniPlayerSlot].
 * It uses fixture state; T3.4 connects the real player queue and position.
 */
@Composable
fun MiniPlayerPlaceholder(
    modifier: Modifier = Modifier,
    onClick: () -> Unit = {},
    track: DummyTrack = DummyLibrary.nowPlaying,
) {
    val haptics = rememberMusikaHaptics()
    var playing by rememberSaveable { mutableStateOf(true) }

    Column(modifier = modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = MusikaSizes.miniPlayer)
                .clickable(
                    onClickLabel = stringResource(R.string.cd_open_now_playing),
                    onClick = onClick,
                )
                .padding(start = MusikaSpacing.md, end = MusikaSpacing.xs),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
        ) {
            MiniArtwork(seed = track.seed, size = 44.dp)
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = track.title,
                    style = MaterialTheme.typography.titleSmall,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = track.artist,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            IconButton(
                onClick = {
                    playing = !playing
                    haptics.play()
                },
            ) {
                Icon(
                    imageVector = if (playing) Icons.Filled.Pause else Icons.Filled.PlayArrow,
                    contentDescription = stringResource(
                        if (playing) R.string.cd_pause else R.string.cd_play,
                    ),
                )
            }
            IconButton(onClick = { haptics.selection() }) {
                Icon(
                    imageVector = Icons.Filled.SkipNext,
                    contentDescription = stringResource(R.string.cd_next),
                )
            }
        }
        LinearProgressIndicator(
            progress = { 0.42f },
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = MusikaSpacing.md)
                .height(2.dp)
                .clip(MaterialTheme.shapes.extraSmall),
            color = MaterialTheme.colorScheme.primary,
            trackColor = MaterialTheme.colorScheme.surfaceContainerHighest,
        )
    }
}
