package io.github.musika.mobile.ui.nowplaying

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.automirrored.filled.QueueMusic
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Repeat
import androidx.compose.material.icons.filled.RepeatOne
import androidx.compose.material.icons.filled.Shuffle
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.filled.StarBorder
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconToggleButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.blur
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.data.LibraryRepository
import io.github.musika.mobile.data.TrackEntity
import io.github.musika.mobile.design.MusikaSizes
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.playback.PlaybackController
import io.github.musika.mobile.playback.PlaybackUiState
import io.github.musika.mobile.playback.RepeatMode
import io.github.musika.mobile.ui.components.CoverArt
import io.github.musika.mobile.ui.components.formatDuration
import kotlinx.coroutines.launch

/**
 * Full-screen Now Playing: blurred cover backdrop, large art, seek, transport,
 * shuffle/repeat, rating/favourite and the queue sheet.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun NowPlayingScreen(
    state: PlaybackUiState,
    playback: PlaybackController,
    repository: LibraryRepository,
    onClose: () -> Unit,
    modifier: Modifier = Modifier,
) {
    var showQueue by remember { mutableStateOf(false) }
    var current by remember(state.currentMediaId) { mutableStateOf<TrackEntity?>(null) }
    val scope = rememberCoroutineScope()

    LaunchedEffect(state.currentMediaId) {
        current = state.currentMediaId?.let { repository.track(it) }
    }

    var dragPosition by remember { mutableFloatStateOf(-1f) }
    val duration = state.durationMs.coerceAtLeast(1L)
    val sliderValue = if (dragPosition >= 0f) dragPosition else state.positionMs.toFloat()
    val artPath = current?.artPath ?: state.artworkUri?.path

    Box(modifier = modifier.fillMaxSize()) {
        // Blurred, toned backdrop built from the same cover.
        CoverArt(
            artPath = artPath,
            seed = state.currentMediaId?.hashCode() ?: 0,
            modifier = Modifier
                .fillMaxSize()
                .blur(64.dp),
            shape = MaterialTheme.shapes.extraSmall,
        )
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(
                    Brush.verticalGradient(
                        listOf(
                            MaterialTheme.colorScheme.surface.copy(alpha = 0.72f),
                            MaterialTheme.colorScheme.surface.copy(alpha = 0.94f),
                        ),
                    ),
                ),
        )
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(horizontal = MusikaSpacing.xl),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = onClose) {
                    Icon(
                        Icons.Filled.KeyboardArrowDown,
                        contentDescription = "Close now playing",
                    )
                }
                Text(
                    text = "Now playing",
                    style = MaterialTheme.typography.labelLarge,
                    modifier = Modifier.weight(1f),
                    textAlign = TextAlign.Center,
                )
                IconButton(onClick = { showQueue = true }) {
                    Icon(
                        Icons.AutoMirrored.Filled.QueueMusic,
                        contentDescription = "Open queue",
                    )
                }
            }
            Spacer(Modifier.height(MusikaSpacing.xl))
            CoverArt(
                artPath = artPath,
                seed = state.currentMediaId?.hashCode() ?: 0,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(320.dp),
                shape = MaterialTheme.shapes.extraLarge,
                contentDescription = state.title,
            )
            Spacer(Modifier.height(MusikaSpacing.xl))
            Text(
                text = state.title ?: "Nothing playing",
                style = MaterialTheme.typography.headlineSmall,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = state.artist ?: "",
                style = MaterialTheme.typography.titleMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )

            Spacer(Modifier.height(MusikaSpacing.md))
            Slider(
                value = sliderValue.coerceIn(0f, duration.toFloat()),
                onValueChange = { dragPosition = it },
                onValueChangeFinished = {
                    if (dragPosition >= 0f) playback.seekTo(dragPosition.toLong())
                    dragPosition = -1f
                },
                valueRange = 0f..duration.toFloat(),
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    formatDuration(sliderValue.toLong()),
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Text(
                    formatDuration(duration),
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            Spacer(Modifier.height(MusikaSpacing.md))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconToggleButton(
                    checked = state.shuffle,
                    onCheckedChange = { playback.setShuffle(it) },
                ) {
                    Icon(
                        Icons.Filled.Shuffle,
                        contentDescription = "Shuffle",
                        tint = if (state.shuffle) {
                            MaterialTheme.colorScheme.primary
                        } else {
                            MaterialTheme.colorScheme.onSurfaceVariant
                        },
                    )
                }
                IconButton(onClick = { playback.previous() }) {
                    Icon(
                        Icons.Filled.SkipPrevious,
                        contentDescription = "Previous track",
                        modifier = Modifier.size(36.dp),
                    )
                }
                IconButton(
                    onClick = { playback.togglePlayPause() },
                    modifier = Modifier.size(MusikaSizes.transportButton),
                ) {
                    Icon(
                        imageVector = if (state.isPlaying) Icons.Filled.Pause else Icons.Filled.PlayArrow,
                        contentDescription = if (state.isPlaying) "Pause" else "Play",
                        modifier = Modifier.size(48.dp),
                    )
                }
                IconButton(onClick = { playback.next() }) {
                    Icon(
                        Icons.Filled.SkipNext,
                        contentDescription = "Next track",
                        modifier = Modifier.size(36.dp),
                    )
                }
                IconToggleButton(
                    checked = state.repeat != RepeatMode.OFF,
                    onCheckedChange = { playback.cycleRepeat() },
                ) {
                    Icon(
                        imageVector = if (state.repeat == RepeatMode.ONE) {
                            Icons.Filled.RepeatOne
                        } else {
                            Icons.Filled.Repeat
                        },
                        contentDescription = when (state.repeat) {
                            RepeatMode.OFF -> "Repeat off"
                            RepeatMode.ALL -> "Repeat all"
                            RepeatMode.ONE -> "Repeat one"
                        },
                        tint = if (state.repeat != RepeatMode.OFF) {
                            MaterialTheme.colorScheme.primary
                        } else {
                            MaterialTheme.colorScheme.onSurfaceVariant
                        },
                    )
                }
            }

            Spacer(Modifier.height(MusikaSpacing.md))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                current?.let { track ->
                    repeat(5) { index ->
                        IconButton(
                            onClick = {
                                scope.launch {
                                    val next = if (track.rating == index + 1) 0 else index + 1
                                    repository.setRating(track.hash, next)
                                    current = repository.track(track.hash)
                                }
                            },
                        ) {
                            Icon(
                                imageVector = if (index < track.rating) {
                                    Icons.Filled.Star
                                } else {
                                    Icons.Filled.StarBorder
                                },
                                contentDescription = "Rate ${index + 1} of 5",
                            )
                        }
                    }
                    IconButton(
                        onClick = {
                            scope.launch {
                                repository.setFavorite(track.hash, !track.favorite)
                                current = repository.track(track.hash)
                            }
                        },
                    ) {
                        Icon(
                            imageVector = if (track.favorite) {
                                Icons.Filled.Favorite
                            } else {
                                Icons.Filled.FavoriteBorder
                            },
                            contentDescription = if (track.favorite) {
                                "Remove from favourites"
                            } else {
                                "Add to favourites"
                            },
                        )
                    }
                }
            }

            LyricsView(
                lyrics = current?.lyrics,
                positionMs = state.positionMs,
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f),
            )
        }
    }

    if (showQueue) {
        ModalBottomSheet(
            onDismissRequest = { showQueue = false },
            sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        ) {
            QueueSheet(
                state = state,
                onSelect = {
                    playback.seekToQueueIndex(it)
                    showQueue = false
                },
            )
        }
    }
}

@Composable
private fun LyricsView(
    lyrics: String?,
    positionMs: Long,
    modifier: Modifier = Modifier,
) {
    if (lyrics.isNullOrBlank()) {
        Box(
            modifier = modifier.padding(MusikaSpacing.lg),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                "No lyrics for this song",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        return
    }
    val lines = remember(lyrics) { parseLyrics(lyrics) }
    val active = lines.indexOfLast { it.first <= positionMs }
    LazyColumn(
        modifier = modifier.padding(top = MusikaSpacing.md),
        verticalArrangement = Arrangement.spacedBy(MusikaSpacing.xs),
    ) {
        itemsIndexed(lines) { index, line ->
            Text(
                text = line.second,
                style = if (index == active) {
                    MaterialTheme.typography.titleMedium
                } else {
                    MaterialTheme.typography.bodyMedium
                },
                color = if (index == active) {
                    MaterialTheme.colorScheme.primary
                } else {
                    MaterialTheme.colorScheme.onSurfaceVariant
                },
                textAlign = TextAlign.Center,
                modifier = Modifier.fillMaxWidth(),
            )
        }
    }
}

private val timestamp = Regex("\\[(\\d+):(\\d+(?:\\.\\d+)?)\\]")

/**
 * LRC lines as (positionMs, text), sorted; untimed lines keep the previous
 * position so plain lyrics still render in order.
 */
fun parseLyrics(text: String): List<Pair<Long, String>> {
    val result = mutableListOf<Pair<Long, String>>()
    var last = 0L
    text.lineSequence().forEach { raw ->
        val matches = timestamp.findAll(raw).toList()
        val content = raw.replace(timestamp, "").trim()
        if (matches.isEmpty()) {
            if (content.isNotEmpty()) result += last to content
        } else {
            matches.forEach { match ->
                val minutes = match.groupValues[1].toLongOrNull() ?: 0L
                val seconds = match.groupValues[2].toDoubleOrNull() ?: 0.0
                last = minutes * 60_000L + (seconds * 1000).toLong()
                if (content.isNotEmpty()) result += last to content
            }
        }
    }
    return result.sortedBy { it.first }
}

@Composable
private fun QueueSheet(
    state: PlaybackUiState,
    onSelect: (Int) -> Unit,
) {
    Column(modifier = Modifier.fillMaxWidth()) {
        Text(
            text = "Up next",
            style = MaterialTheme.typography.titleLarge,
            modifier = Modifier.padding(
                horizontal = MusikaSpacing.xl,
                vertical = MusikaSpacing.sm,
            ),
        )
        LazyColumn(
            modifier = Modifier
                .fillMaxWidth()
                .height(420.dp),
        ) {
            itemsIndexed(state.queue, key = { _, entry -> entry.mediaId }) { index, entry ->
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(
                            horizontal = MusikaSpacing.xl,
                            vertical = MusikaSpacing.md,
                        ),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
                ) {
                    Text(
                        text = (index + 1).toString(),
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = entry.title ?: "Unknown",
                            style = MaterialTheme.typography.titleSmall,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            color = if (index == state.currentIndex) {
                                MaterialTheme.colorScheme.primary
                            } else {
                                Color.Unspecified
                            },
                        )
                        Text(
                            text = entry.artist ?: "",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    Text(
                        text = formatDuration(entry.durationMs),
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
    }
}
