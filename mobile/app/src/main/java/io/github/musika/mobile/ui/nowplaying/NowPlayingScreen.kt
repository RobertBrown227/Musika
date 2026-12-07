package io.github.musika.mobile.ui.nowplaying

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.QueueMusic
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material.icons.filled.KeyboardArrowDown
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
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.animation.togetherWith
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.data.LibraryRepository
import io.github.musika.mobile.data.TrackEntity
import io.github.musika.mobile.design.ArtBackdrop
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.rememberArtColors
import io.github.musika.mobile.ui.queue.LocalQueuePeek
import io.github.musika.mobile.playback.PlaybackController
import io.github.musika.mobile.playback.PlaybackUiState
import io.github.musika.mobile.playback.RepeatMode
import io.github.musika.mobile.ui.components.CoverArt
import io.github.musika.mobile.ui.components.formatDuration
import kotlinx.coroutines.launch

/**
 * Full-screen Now Playing.
 *
 * The record owns the screen: its cover sets the page colour, it is the largest
 * object in the app, and everything else is a control arranged around it. One
 * accent colour (from that cover) marks the play button, the seek fill and the
 * active shuffle/repeat states, so the eye always knows where "play" is.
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
    var showLyrics by remember { mutableStateOf(false) }
    var current by remember(state.currentMediaId) { mutableStateOf<TrackEntity?>(null) }
    val scope = rememberCoroutineScope()

    LaunchedEffect(state.currentMediaId) {
        current = state.currentMediaId?.let { repository.track(it) }
    }

    var dragPosition by remember { mutableFloatStateOf(-1f) }
    var sheetOffset by remember { mutableFloatStateOf(0f) }
    val duration = state.durationMs.coerceAtLeast(1L)
    val sliderValue = if (dragPosition >= 0f) dragPosition else state.positionMs.toFloat()
    val artPath = current?.artPath ?: state.artworkUri?.path
    val colors = rememberArtColors(artPath)
    val dismissThreshold = with(LocalDensity.current) { 140.dp.toPx() }
    val peekHost = LocalQueuePeek.current

    ArtBackdrop(artPath = artPath, topAlpha = 0.78f) {
        BoxWithConstraints(
            modifier = modifier
                .fillMaxSize()
                .graphicsLayer { translationY = sheetOffset }
                .pointerInput(Unit) {
                    detectVerticalDragGestures(
                        onVerticalDrag = { _, delta ->
                            if (delta > 0 || sheetOffset > 0f) {
                                sheetOffset = (sheetOffset + delta).coerceAtLeast(0f)
                            }
                        },
                        onDragEnd = {
                            if (sheetOffset > dismissThreshold) onClose() else sheetOffset = 0f
                        },
                        onDragCancel = { sheetOffset = 0f },
                    )
                },
        ) {
            val artSize = minOf(maxWidth - MusikaSpacing.xxl, maxHeight * 0.42f)

            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = MusikaSpacing.xl),
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .windowInsetsPadding(WindowInsets.statusBars),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    IconButton(onClick = onClose) {
                        Icon(
                            Icons.Filled.KeyboardArrowDown,
                            contentDescription = "Close now playing",
                        )
                    }
                    Column(
                        modifier = Modifier.weight(1f),
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Text(
                            text = "Playing from",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        Text(
                            text = current?.album?.takeIf { it.isNotBlank() }
                                ?: state.artist
                                ?: "Your library",
                            style = MaterialTheme.typography.labelLarge,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    IconButton(onClick = {
                        if (peekHost != null) peekHost.open = true else showQueue = true
                    }) {
                        Icon(
                            Icons.AutoMirrored.Filled.QueueMusic,
                            contentDescription = "Open queue",
                        )
                    }
                }

                Spacer(Modifier.weight(0.5f))

                androidx.compose.animation.AnimatedContent(
                    targetState = artPath,
                    transitionSpec = {
                        (androidx.compose.animation.fadeIn(
                            androidx.compose.animation.core.tween(260),
                        ) + androidx.compose.animation.scaleIn(
                            initialScale = 0.96f,
                            animationSpec = androidx.compose.animation.core.tween(320),
                        )) togetherWith (androidx.compose.animation.fadeOut(
                            androidx.compose.animation.core.tween(180),
                        ))
                    },
                    modifier = Modifier.align(Alignment.CenterHorizontally),
                    label = "art",
                ) { shown ->
                    CoverArt(
                        artPath = shown,
                        seed = state.currentMediaId?.hashCode() ?: 0,
                        modifier = Modifier.size(artSize),
                        shape = MaterialTheme.shapes.medium,
                        contentDescription = state.title,
                    )
                }

                Spacer(Modifier.weight(0.6f))

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = state.title ?: "Nothing playing",
                            style = MaterialTheme.typography.headlineSmall.copy(
                                fontWeight = FontWeight.Bold,
                            ),
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Text(
                            text = state.artist ?: "",
                            style = MaterialTheme.typography.bodyLarge,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    current?.let { track ->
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
                                tint = if (track.favorite) colors.accent else MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    }
                }

                Spacer(Modifier.height(MusikaSpacing.md))

                Slider(
                    value = sliderValue.coerceIn(0f, duration.toFloat()),
                    onValueChange = { dragPosition = it },
                    onValueChangeFinished = {
                        if (dragPosition >= 0f) playback.seekTo(dragPosition.toLong())
                        dragPosition = -1f
                    },
                    valueRange = 0f..duration.toFloat(),
                    colors = SliderDefaults.colors(
                        thumbColor = colors.accent,
                        activeTrackColor = colors.accent,
                        inactiveTrackColor = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.18f),
                    ),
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

                Spacer(Modifier.height(MusikaSpacing.sm))

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    IconToggleButton(
                        checked = state.shuffle,
                        onCheckedChange = { playback.setShuffle(it) },
                        modifier = Modifier.size(48.dp),
                    ) {
                        Icon(
                            Icons.Filled.Shuffle,
                            contentDescription = "Shuffle",
                            tint = if (state.shuffle) {
                                colors.accent
                            } else {
                                MaterialTheme.colorScheme.onSurfaceVariant
                            },
                        )
                    }
                    IconButton(
                        onClick = { playback.previous() },
                        modifier = Modifier.size(56.dp),
                    ) {
                        Icon(
                            Icons.Filled.SkipPrevious,
                            contentDescription = "Previous track",
                            modifier = Modifier.size(38.dp),
                        )
                    }
                    // The one accent surface on the screen: the primary action.
                    Surface(
                        shape = CircleShape,
                        color = colors.accent,
                        modifier = Modifier
                            .size(72.dp)
                            .clickable { playback.togglePlayPause() },
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            androidx.compose.animation.AnimatedContent(
                                targetState = state.isPlaying,
                                transitionSpec = {
                                    (androidx.compose.animation.fadeIn(
                                        androidx.compose.animation.core.tween(140),
                                    ) + androidx.compose.animation.scaleIn(
                                        initialScale = 0.72f,
                                    )) togetherWith (androidx.compose.animation.fadeOut(
                                        androidx.compose.animation.core.tween(110),
                                    ) + androidx.compose.animation.scaleOut(
                                        targetScale = 0.72f,
                                    ))
                                },
                                label = "playPause",
                            ) { playing ->
                                Icon(
                                    imageVector = if (playing) {
                                        Icons.Filled.Pause
                                    } else {
                                        Icons.Filled.PlayArrow
                                    },
                                    contentDescription = if (playing) "Pause" else "Play",
                                    tint = colors.onAccent,
                                    modifier = Modifier.size(38.dp),
                                )
                            }
                        }
                    }
                    IconButton(
                        onClick = { playback.next() },
                        modifier = Modifier.size(56.dp),
                    ) {
                        Icon(
                            Icons.Filled.SkipNext,
                            contentDescription = "Next track",
                            modifier = Modifier.size(38.dp),
                        )
                    }
                    IconToggleButton(
                        checked = state.repeat != RepeatMode.OFF,
                        onCheckedChange = { playback.cycleRepeat() },
                        modifier = Modifier.size(48.dp),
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
                                colors.accent
                            } else {
                                MaterialTheme.colorScheme.onSurfaceVariant
                            },
                        )
                    }
                }

                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(top = MusikaSpacing.sm, bottom = MusikaSpacing.lg),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    current?.let { track ->
                        Row(
                            modifier = Modifier.weight(1f),
                            horizontalArrangement = Arrangement.spacedBy(2.dp),
                        ) {
                            repeat(5) { index ->
                                Icon(
                                    imageVector = if (index < track.rating) {
                                        Icons.Filled.Star
                                    } else {
                                        Icons.Filled.StarBorder
                                    },
                                    contentDescription = "Rate ${index + 1} of 5",
                                    tint = if (index < track.rating) {
                                        colors.accent
                                    } else {
                                        MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.55f)
                                    },
                                    modifier = Modifier
                                        .size(22.dp)
                                        .clip(CircleShape)
                                        .clickable {
                                            scope.launch {
                                                val next = if (track.rating == index + 1) 0 else index + 1
                                                repository.setRating(track.hash, next)
                                                current = repository.track(track.hash)
                                            }
                                        }
                                        .padding(1.dp),
                                )
                            }
                        }
                    }
                    // A control with nothing behind it is not shown (no dead
                    // buttons): lyrics only appear when this song has them.
                    if (!current?.lyrics.isNullOrBlank()) {
                        TextButton(onClick = { showLyrics = true }) {
                            Text(text = "Lyrics", color = colors.accent)
                        }
                    }
                }
            }
        }
    }

    if (showQueue) {
        ModalBottomSheet(
            onDismissRequest = { showQueue = false },
            sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        ) {
            QueueSheet(
                state = state,
                accent = colors.accent,
                onSelect = {
                    playback.seekToQueueIndex(it)
                    showQueue = false
                },
            )
        }
    }

    if (showLyrics) {
        ModalBottomSheet(
            onDismissRequest = { showLyrics = false },
            sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        ) {
            LyricsSheet(
                lyrics = current?.lyrics,
                title = state.title,
                positionMs = state.positionMs,
                accent = colors.accent,
            )
        }
    }
}

@Composable
private fun LyricsSheet(
    lyrics: String?,
    title: String?,
    positionMs: Long,
    accent: Color,
) {
    Column(modifier = Modifier.fillMaxWidth()) {
        Text(
            text = "Lyrics",
            style = MaterialTheme.typography.titleLarge,
            modifier = Modifier.padding(
                start = MusikaSpacing.xl,
                end = MusikaSpacing.xl,
                top = MusikaSpacing.sm,
            ),
        )
        Text(
            text = title ?: "",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(
                start = MusikaSpacing.xl,
                end = MusikaSpacing.xl,
                bottom = MusikaSpacing.md,
            ),
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        if (lyrics.isNullOrBlank()) {
            Text(
                text = "No lyrics for this song yet.",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(MusikaSpacing.xl),
            )
        } else {
            val lines = remember(lyrics) { parseLyrics(lyrics) }
            val active = lines.indexOfLast { it.first <= positionMs }
            LazyColumn(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(420.dp)
                    .padding(horizontal = MusikaSpacing.xl),
                verticalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
            ) {
                itemsIndexed(lines) { index, line ->
                    Text(
                        text = line.second,
                        style = if (index == active) {
                            MaterialTheme.typography.titleMedium
                        } else {
                            MaterialTheme.typography.bodyLarge
                        },
                        color = if (index == active) accent else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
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
    accent: Color,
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
                .height(440.dp),
        ) {
            itemsIndexed(state.queue, key = { _, entry -> entry.mediaId }) { index, entry ->
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { onSelect(index) }
                        .background(
                            if (index == state.currentIndex) {
                                MaterialTheme.colorScheme.onSurface.copy(alpha = 0.06f)
                            } else {
                                Color.Transparent
                            },
                        )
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
                            color = if (index == state.currentIndex) accent else Color.Unspecified,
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
