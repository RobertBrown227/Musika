package io.github.musika.mobile.ui.queue

import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.spring
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectDragGesturesAfterLongPress
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.DragHandle
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Reorder
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.zIndex
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.components.MiniArtwork
import io.github.musika.mobile.design.rememberArtColors
import io.github.musika.mobile.playback.PlaybackController
import io.github.musika.mobile.ui.components.formatDuration
import kotlin.math.roundToInt

/**
 * The queue as a first-class destination.
 *
 * Two modes on the same list: tapping a row jumps to it, and Reorder turns the
 * list into a sortable one where a drag moves a row immediately (no long-press
 * threshold to wait for). Both share the same spring placement and haptic ticks,
 * so the tab and the peek feel like one thing.
 */
@Composable
fun QueueScreen(
    playback: PlaybackController,
    repository: io.github.musika.mobile.data.LibraryRepository,
    onOpenNowPlaying: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val state = playback.state.collectAsState().value
    val colors = rememberArtColors(state.artworkUri?.path)
    val haptics = LocalHapticFeedback.current
    val density = LocalDensity.current
    val rowHeight = with(density) { QUEUE_SCREEN_ROW.toPx() }

    var coverArt by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    LaunchedEffect(state.queue.map { it.mediaId }) {
        coverArt = runCatching {
            repository.artByHash(state.queue.mapNotNull { it.mediaId })
        }.getOrDefault(emptyMap())
    }

    var reordering by remember { mutableStateOf(false) }
    var draggingIndex by remember { mutableIntStateOf(-1) }
    var dragOffset by remember { mutableFloatStateOf(0f) }

    Column(
        modifier = modifier
            .fillMaxSize()
            .windowInsetsPadding(WindowInsets.statusBars),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(
                    start = MusikaSpacing.screen,
                    end = MusikaSpacing.sm,
                    top = MusikaSpacing.lg,
                    bottom = MusikaSpacing.sm,
                ),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "Queue",
                    style = MaterialTheme.typography.headlineMedium.copy(
                        fontWeight = FontWeight.Bold,
                    ),
                )
                Text(
                    text = when {
                        state.queue.isEmpty() -> "Nothing queued"
                        state.currentIndex >= 0 ->
                            "${state.queue.size - state.currentIndex - 1} songs after this"
                        else -> "${state.queue.size} songs"
                    },
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            if (state.currentIndex >= 0 && state.queue.size > state.currentIndex + 1) {
                TextButton(
                    onClick = { playback.clearUpcoming() },
                    colors = ButtonDefaults.textButtonColors(
                        contentColor = MaterialTheme.colorScheme.onSurfaceVariant,
                    ),
                ) { Text("Clear all") }
            }
            IconButton(
                onClick = { reordering = !reordering },
                enabled = state.queue.size > 1,
            ) {
                Icon(
                    Icons.Filled.Reorder,
                    contentDescription = if (reordering) "Done reordering" else "Reorder the queue",
                    tint = if (reordering) colors.accent else MaterialTheme.colorScheme.onSurface,
                )
            }
        }

        if (state.queue.isEmpty()) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(MusikaSpacing.screen),
                verticalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
            ) {
                Text("Nothing queued yet", style = MaterialTheme.typography.titleMedium)
                Text(
                    "Play an album or a playlist and it lands here. Hold a song anywhere " +
                        "in the app and drag it right to drop it into this list.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            return@Column
        }

        LazyColumn(
            state = rememberLazyListState(),
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(
                start = MusikaSpacing.sm,
                end = MusikaSpacing.sm,
                bottom = MusikaSpacing.xxl,
            ),
        ) {
            itemsIndexed(state.queue) { index, entry ->
                val isCurrent = index == state.currentIndex
                val isDragging = index == draggingIndex
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(QUEUE_SCREEN_ROW)
                        .zIndex(if (isDragging) 2f else 0f)
                        .graphicsLayer {
                            translationY = if (isDragging) dragOffset else 0f
                            scaleX = if (isDragging) 1.03f else 1f
                            scaleY = if (isDragging) 1.03f else 1f
                            shadowElevation = if (isDragging) 16f else 0f
                        }
                        .clip(RoundedCornerShape(12.dp))
                        .background(
                            when {
                                isDragging -> MaterialTheme.colorScheme.surfaceContainerHighest
                                isCurrent -> MaterialTheme.colorScheme.onSurface.copy(alpha = 0.06f)
                                else -> Color.Transparent
                            },
                        )
                        .clickable(onClickLabel = entry.title ?: "Play") {
                            if (!reordering) playback.seekToQueueIndex(index)
                        }
                        .padding(horizontal = MusikaSpacing.sm)
                        .then(
                            if (reordering) {
                                Modifier.pointerInput(index, state.queue.size) {
                                    detectDragGestures(
                                        onDragStart = {
                                            draggingIndex = index
                                            dragOffset = 0f
                                            haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                                        },
                                        onDrag = { change, amount ->
                                            change.consume()
                                            if (draggingIndex < 0) return@detectDragGestures
                                            dragOffset += amount.y
                                            val target = (draggingIndex + (dragOffset / rowHeight).roundToInt())
                                                .coerceIn(0, state.queue.lastIndex.coerceAtLeast(0))
                                            if (target != draggingIndex) {
                                                playback.moveQueueItem(draggingIndex, target)
                                                dragOffset -= (target - draggingIndex) * rowHeight
                                                draggingIndex = target
                                                haptics.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                            }
                                        },
                                        onDragEnd = { draggingIndex = -1; dragOffset = 0f },
                                        onDragCancel = { draggingIndex = -1; dragOffset = 0f },
                                    )
                                }
                            } else {
                                Modifier.pointerInput(index, state.queue.size) {
                                    detectDragGesturesAfterLongPress(
                                        onDragStart = {
                                            draggingIndex = index
                                            dragOffset = 0f
                                            haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                                        },
                                        onDrag = { change, amount ->
                                            change.consume()
                                            if (draggingIndex < 0) return@detectDragGesturesAfterLongPress
                                            dragOffset += amount.y
                                            val target = (draggingIndex + (dragOffset / rowHeight).roundToInt())
                                                .coerceIn(0, state.queue.lastIndex.coerceAtLeast(0))
                                            if (target != draggingIndex) {
                                                playback.moveQueueItem(draggingIndex, target)
                                                dragOffset -= (target - draggingIndex) * rowHeight
                                                draggingIndex = target
                                                haptics.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                            }
                                        },
                                        onDragEnd = { draggingIndex = -1; dragOffset = 0f },
                                        onDragCancel = { draggingIndex = -1; dragOffset = 0f },
                                    )
                                }
                            },
                        ),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
                ) {
                    Box(modifier = Modifier.size(28.dp), contentAlignment = Alignment.Center) {
                        if (isCurrent) {
                            Icon(
                                Icons.Filled.PlayArrow,
                                contentDescription = "Now playing",
                                tint = colors.accent,
                                modifier = Modifier.size(20.dp),
                            )
                        } else {
                            Text(
                                text = "${index + 1}",
                                style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    }
                    MiniArtwork(
                        seed = (entry.mediaId ?: "").hashCode(),
                        size = 48.dp,
                        artPath = coverArt[entry.mediaId],
                    )
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = entry.title ?: "Unknown",
                            style = MaterialTheme.typography.titleSmall,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            color = if (isCurrent) colors.accent else Color.Unspecified,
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
                    if (reordering) {
                        Icon(
                            Icons.Filled.DragHandle,
                            contentDescription = "Drag to reorder",
                            tint = colors.accent,
                            modifier = Modifier.size(22.dp),
                        )
                    }
                }
            }
        }
    }
}

private val QUEUE_SCREEN_ROW = 64.dp
