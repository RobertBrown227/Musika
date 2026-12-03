package io.github.musika.mobile.ui.placeholders

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Repeat
import androidx.compose.material.icons.filled.Shuffle
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material.icons.automirrored.outlined.Notes
import androidx.compose.material.icons.automirrored.outlined.QueueMusic
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.R
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.components.ArtworkBackdrop
import io.github.musika.mobile.design.components.artworkBrush
import io.github.musika.mobile.design.rememberMusikaHaptics

/**
 * Full-screen Now Playing placeholder.
 *
 * Intentionally a dark, artwork-led surface in both themes: the cover supplies
 * the colour and white text keeps contrast predictable. Everything here is
 * fixture state except the layout and haptics.
 *
 * TODO(T3.5): real player state, seek/queue/lyrics, shared-element cover via
 * `NowPlayingHost`, and a blurred artwork backdrop.
 */
@Composable
fun NowPlayingPlaceholder(
    modifier: Modifier = Modifier,
    onClose: () -> Unit = {},
) {
    val track = DummyLibrary.nowPlaying
    var playing by rememberSaveable { mutableStateOf(true) }
    var favourite by rememberSaveable { mutableStateOf(false) }
    var position by rememberSaveable { mutableFloatStateOf(0.42f) }
    val haptics = rememberMusikaHaptics()

    val ink = Color.White
    val inkMuted = Color.White.copy(alpha = 0.72f)

    Box(
        modifier = modifier
            .fillMaxSize()
            .background(artworkBrush(track.seed)),
    ) {
        Box(
            modifier = Modifier
                .matchParentSize()
                .background(
                    Brush.verticalGradient(
                        colors = listOf(
                            Color(0x59000000),
                            Color(0xD9111919),
                            Color(0xFF0A1010),
                        ),
                    ),
                ),
        )

        Column(
            modifier = Modifier
                .fillMaxSize()
                .statusBarsPadding()
                .navigationBarsPadding()
                .padding(horizontal = MusikaSpacing.screen),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = MusikaSpacing.xs),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = onClose) {
                    Icon(
                        imageVector = Icons.Filled.KeyboardArrowDown,
                        contentDescription = stringResource(R.string.cd_close_now_playing),
                        tint = ink,
                    )
                }
                Column(
                    modifier = Modifier.weight(1f),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Text(
                        text = "Playing from",
                        style = MaterialTheme.typography.labelSmall,
                        color = inkMuted,
                    )
                    Text(
                        text = "Library",
                        style = MaterialTheme.typography.labelLarge,
                        color = ink,
                    )
                }
                IconButton(onClick = { /* TODO(T3.5): track overflow menu */ }) {
                    Icon(
                        imageVector = Icons.Filled.MoreVert,
                        contentDescription = stringResource(R.string.cd_more),
                        tint = ink,
                    )
                }
            }

            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f)
                    .padding(vertical = MusikaSpacing.lg),
                contentAlignment = Alignment.Center,
            ) {
                ArtworkBackdrop(
                    seed = track.seed,
                    modifier = Modifier
                        .fillMaxWidth(0.92f)
                        .aspectRatio(1f),
                    shape = MaterialTheme.shapes.extraLarge,
                )
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = track.title,
                        style = MaterialTheme.typography.headlineSmall,
                        color = ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        text = "${track.artist} · ${track.album}",
                        style = MaterialTheme.typography.bodyMedium,
                        color = inkMuted,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                IconButton(
                    onClick = {
                        favourite = !favourite
                        haptics.favourite(favourite)
                    },
                ) {
                    Icon(
                        imageVector = if (favourite) {
                            Icons.Filled.Favorite
                        } else {
                            Icons.Filled.FavoriteBorder
                        },
                        contentDescription = stringResource(
                            if (favourite) R.string.cd_favourite_remove else R.string.cd_favourite_add,
                        ),
                        tint = if (favourite) Color(0xFFFFAFD3) else ink,
                    )
                }
            }

            Slider(
                value = position,
                onValueChange = { position = it },
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = MusikaSpacing.sm),
                colors = SliderDefaults.colors(
                    thumbColor = ink,
                    activeTrackColor = ink,
                    inactiveTrackColor = ink.copy(alpha = 0.28f),
                ),
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = "1:42",
                    style = MaterialTheme.typography.labelSmall,
                    color = inkMuted,
                )
                Text(
                    text = track.durationLabel,
                    style = MaterialTheme.typography.labelSmall,
                    color = inkMuted,
                )
            }

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = MusikaSpacing.sm),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceEvenly,
            ) {
                IconButton(onClick = { haptics.selection() }) {
                    Icon(
                        imageVector = Icons.Filled.Shuffle,
                        contentDescription = stringResource(R.string.cd_shuffle),
                        tint = ink,
                    )
                }
                IconButton(onClick = { haptics.selection() }) {
                    Icon(
                        imageVector = Icons.Filled.SkipPrevious,
                        contentDescription = stringResource(R.string.cd_previous),
                        tint = ink,
                    )
                }
                FilledIconButton(
                    onClick = {
                        playing = !playing
                        haptics.play()
                    },
                    modifier = Modifier.size(64.dp),
                    colors = IconButtonDefaults.filledIconButtonColors(
                        containerColor = ink,
                        contentColor = Color(0xFF101616),
                    ),
                ) {
                    Icon(
                        imageVector = if (playing) Icons.Filled.Pause else Icons.Filled.PlayArrow,
                        contentDescription = stringResource(
                            if (playing) R.string.cd_pause else R.string.cd_play,
                        ),
                        modifier = Modifier.size(32.dp),
                    )
                }
                IconButton(onClick = { haptics.selection() }) {
                    Icon(
                        imageVector = Icons.Filled.SkipNext,
                        contentDescription = stringResource(R.string.cd_next),
                        tint = ink,
                    )
                }
                IconButton(onClick = { haptics.selection() }) {
                    Icon(
                        imageVector = Icons.Filled.Repeat,
                        contentDescription = stringResource(R.string.cd_repeat),
                        tint = ink,
                    )
                }
            }

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = MusikaSpacing.sm),
                horizontalArrangement = Arrangement.SpaceEvenly,
            ) {
                TextButton(onClick = { /* TODO(T3.5): queue sheet */ }) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Outlined.QueueMusic,
                        contentDescription = null,
                        tint = inkMuted,
                        modifier = Modifier.size(20.dp),
                    )
                    Spacer(modifier = Modifier.size(MusikaSpacing.sm))
                    Text(
                        text = "Queue",
                        color = inkMuted,
                        textAlign = TextAlign.Center,
                    )
                }
                TextButton(onClick = { /* TODO(T3.5): lyrics sheet */ }) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Outlined.Notes,
                        contentDescription = null,
                        tint = inkMuted,
                        modifier = Modifier.size(20.dp),
                    )
                    Spacer(modifier = Modifier.size(MusikaSpacing.sm))
                    Text(
                        text = "Lyrics",
                        color = inkMuted,
                    )
                }
            }
        }
    }
}
