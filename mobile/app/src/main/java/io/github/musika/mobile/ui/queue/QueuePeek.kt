package io.github.musika.mobile.ui.queue

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.spring
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGesturesAfterLongPress
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.DragHandle
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.zIndex
import io.github.musika.mobile.data.TrackEntity
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.components.MiniArtwork
import io.github.musika.mobile.design.rememberArtColors
import io.github.musika.mobile.playback.PlaybackController
import io.github.musika.mobile.playback.PlaybackTrack
import io.github.musika.mobile.ui.components.CoverArt
import io.github.musika.mobile.ui.components.formatDuration
import kotlin.math.roundToInt

/**
 * Shared state for the queue peek.
 *
 * One instance lives in the app shell. A track row starts a drag on long press,
 * the panel slides in from the right, the ghost follows the finger in root
 * coordinates, and the release drops into the queue at the insertion line.
 */
class QueuePeekState {

    var open by mutableStateOf(false)

    /** The track being carried, if any. */
    var ghost by mutableStateOf<PlaybackTrack?>(null)
        private set

    /** The dragged row's full entity, used for the ghost's cover. */
    var ghostSource by mutableStateOf<TrackEntity?>(null)
        private set

    var ghostX by mutableFloatStateOf(0f)
        private set
    var ghostY by mutableFloatStateOf(0f)
        private set

    /** Where the carried track would land; -1 when it is not over the panel. */
    var dropIndex by mutableIntStateOf(-1)
        private set

    /** Panel geometry in root coordinates, measured by the host. */
    var panelLeft by mutableFloatStateOf(Float.MAX_VALUE)
    var listTop by mutableFloatStateOf(0f)
    var rowHeight by mutableFloatStateOf(0f)

    /** Installed by the host so rows can drop without holding a controller. */
    var onDrop: ((PlaybackTrack, Int) -> Unit)? = null

    val dragging: Boolean get() = ghost != null

    fun beginDrag(track: PlaybackTrack, source: TrackEntity?, x: Float, y: Float) {
        ghost = track
        ghostSource = source
        ghostX = x
        ghostY = y
        dropIndex = -1
        open = true
    }

    fun dragBy(dx: Float, dy: Float) {
        if (ghost == null) return
        ghostX += dx
        ghostY += dy
        dropIndex = if (ghostX >= panelLeft && rowHeight > 0f) {
            ((ghostY - listTop) / rowHeight).roundToInt().coerceAtLeast(0)
        } else {
            -1
        }
    }

    fun endDrag() {
        val track = ghost
        val index = dropIndex
        if (track != null && index >= 0) onDrop?.invoke(track, index)
        ghost = null
        ghostSource = null
        dropIndex = -1
        // The panel stays open: a hold is also how you browse the queue.
    }

    fun close() {
        open = false
        ghost = null
        ghostSource = null
        dropIndex = -1
    }
}

/** Null outside the app shell, which is what keeps previews and tests simple. */
val LocalQueuePeek = compositionLocalOf<QueuePeekState?> { null }

/**
 * The queue panel and the carried-track ghost.
 *
 * Sits above the whole app so any list can feed it. The panel is not modal in
 * the blocking sense: the scrim closes it on tap, and the page underneath stays
 * where it was.
 */
@Composable
fun QueuePeekHost(
    state: QueuePeekState,
    playback: PlaybackController,
    repository: io.github.musika.mobile.data.LibraryRepository? = null,
    modifier: Modifier = Modifier,
) {
    val queue = playback.state.collectAsState().value
    val colors = rememberArtColors(playback.state.value.queue.firstOrNull()?.artworkUri?.path)
    val density = LocalDensity.current

    // The panel talks to the controller through the state, so rows stay dumb.
    SideEffect {
        state.onDrop = { track, index -> playback.addToQueue(listOf(track), index) }
    }

    val progress = remember { Animatable(0f) }
    LaunchedEffect(state.open) {
        progress.animateTo(
            targetValue = if (state.open) 1f else 0f,
            animationSpec = spring(dampingRatio = 0.82f, stiffness = Spring.StiffnessMediumLow),
        )
    }

    BoxWithConstraints(modifier = modifier.fillMaxSize()) {
        val panelWidth = minOf(maxWidth * 0.86f, 360.dp)
        val panelWidthPx = with(density) { panelWidth.toPx() }

        if (progress.value > 0.001f) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color.Black.copy(alpha = 0.42f * progress.value))
                    .clickable(
                        interactionSource = null,
                        indication = null,
                        onClickLabel = "Close the queue",
                    ) { state.close() },
            )
        }

        Box(
            modifier = Modifier
                .align(Alignment.CenterEnd)
                .width(panelWidth)
                .fillMaxHeight()
                .offset {
                    IntOffset(
                        x = ((1f - progress.value) * panelWidthPx).roundToInt(),
                        y = 0,
                    )
                }
                .onGloballyPositioned { coords ->
                    state.panelLeft = coords.positionInRoot().x
                },
        ) {
            Surface(
                modifier = Modifier.fillMaxSize(),
                color = MaterialTheme.colorScheme.surfaceContainerLow,
                shape = RoundedCornerShape(topStart = 28.dp, bottomStart = 28.dp),
                tonalElevation = 0.dp,
            ) {
                Column(modifier = Modifier.fillMaxSize()) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(
                                start = MusikaSpacing.lg,
                                end = MusikaSpacing.sm,
                                top = MusikaSpacing.lg,
                                bottom = MusikaSpacing.sm,
                            ),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "Up next",
                                style = MaterialTheme.typography.titleLarge.copy(
                                    fontWeight = FontWeight.Bold,
                                ),
                            )
                            Text(
                                text = queueLabel(queue.queue.size, queue.currentIndex),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                        if (queue.currentIndex >= 0 && queue.queue.size > queue.currentIndex + 1) {
                            TextButton(
                                onClick = { playback.clearUpcoming() },
                                colors = androidx.compose.material3.ButtonDefaults.textButtonColors(
                                    contentColor = MaterialTheme.colorScheme.onSurfaceVariant,
                                ),
                            ) { Text("Clear") }
                        }
                        IconButton(onClick = { state.close() }) {
                            Icon(Icons.Filled.Close, contentDescription = "Close the queue")
                        }
                    }

                    if (queue.queue.isEmpty()) {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(MusikaSpacing.lg),
                            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.xs),
                        ) {
                            Text(
                                "Nothing queued",
                                style = MaterialTheme.typography.titleSmall,
                            )
                            Text(
                                "Hold a song in any list and drag it here to line it up next.",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    } else {
                        QueueList(
                            state = state,
                            playback = playback,
                            accent = colors.accent,
                            repository = repository,
                        )
                    }
                }
            }
        }

        val ghostTrack = state.ghost
        if (ghostTrack != null) {
            GhostCard(
                track = ghostTrack,
                source = state.ghostSource,
                x = state.ghostX,
                y = state.ghostY,
            )
        }
    }
}

private fun queueLabel(count: Int, currentIndex: Int): String {
    if (count <= 0) return "Empty"
    val remaining = if (currentIndex >= 0) count - currentIndex - 1 else count
    return if (remaining == 1) "1 song after this" else "$remaining songs after this"
}

@Composable
private fun QueueList(
    state: QueuePeekState,
    playback: PlaybackController,
    accent: Color,
    repository: io.github.musika.mobile.data.LibraryRepository?,
) {
    val queue = playback.state.collectAsState().value
    val haptics = LocalHapticFeedback.current
    val density = LocalDensity.current
    val listState = rememberLazyListState()
    val rowHeight = with(density) { QUEUE_ROW.toPx() }

    var draggingIndex by remember { mutableIntStateOf(-1) }
    var dragOffset by remember { mutableFloatStateOf(0f) }
    var coverArt by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    LaunchedEffect(queue.queue.map { it.mediaId }) {
        if (repository != null) {
            coverArt = runCatching {
                repository.artByHash(queue.queue.mapNotNull { it.mediaId })
            }.getOrDefault(emptyMap())
        }
    }

    LazyColumn(
        state = listState,
        modifier = Modifier
            .fillMaxSize()
            .onGloballyPositioned { coords ->
                state.listTop = coords.positionInRoot().y
                state.rowHeight = rowHeight
            },
        contentPadding = androidx.compose.foundation.layout.PaddingValues(
            start = MusikaSpacing.sm,
            end = MusikaSpacing.sm,
            bottom = MusikaSpacing.xxl,
        ),
    ) {
        itemsIndexed(queue.queue) { index, entry ->
            val isCurrent = index == queue.currentIndex
            val isDragging = index == draggingIndex
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(QUEUE_ROW)
                    .zIndex(if (isDragging) 2f else 0f)
                    .graphicsLayer {
                        translationY = if (isDragging) dragOffset else 0f
                        scaleX = if (isDragging) 1.02f else 1f
                        scaleY = if (isDragging) 1.02f else 1f
                        shadowElevation = if (isDragging) 12f else 0f
                    }
                    .clip(MaterialTheme.shapes.medium)
                    .background(
                        if (isDragging) {
                            MaterialTheme.colorScheme.surfaceContainerHighest
                        } else if (isCurrent) {
                            MaterialTheme.colorScheme.onSurface.copy(alpha = 0.06f)
                        } else {
                            Color.Transparent
                        },
                    )
                    .clickable(onClickLabel = entry.title ?: "Play") {
                        playback.seekToQueueIndex(index)
                    }
                    .padding(horizontal = MusikaSpacing.sm)
                    .pointerInput(index, queue.queue.size) {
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
                                    .coerceIn(0, queue.queue.lastIndex.coerceAtLeast(0))
                                if (target != draggingIndex) {
                                    playback.moveQueueItem(draggingIndex, target)
                                    dragOffset -= (target - draggingIndex) * rowHeight
                                    draggingIndex = target
                                    haptics.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                }
                            },
                            onDragEnd = {
                                draggingIndex = -1
                                dragOffset = 0f
                            },
                            onDragCancel = {
                                draggingIndex = -1
                                dragOffset = 0f
                            },
                        )
                    },
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
            ) {
                Box(
                    modifier = Modifier.width(20.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    if (isCurrent) {
                        Icon(
                            Icons.Filled.PlayArrow,
                            contentDescription = "Now playing",
                            tint = accent,
                            modifier = Modifier.size(18.dp),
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
                    size = 40.dp,
                    artPath = coverArt[entry.mediaId],
                )
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = entry.title ?: "Unknown",
                        style = MaterialTheme.typography.titleSmall,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        color = if (isCurrent) accent else Color.Unspecified,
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
                Icon(
                    Icons.Filled.DragHandle,
                    contentDescription = "Hold to reorder",
                    tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.6f),
                    modifier = Modifier.size(20.dp),
                )
            }
        }
    }
}

/** The track under the finger while it is being carried to the queue. */
@Composable
private fun GhostCard(
    track: PlaybackTrack,
    source: TrackEntity?,
    x: Float,
    y: Float,
) {
    val density = LocalDensity.current
    val widthPx = with(density) { 240.dp.toPx() }
    val heightPx = with(density) { 56.dp.toPx() }
    Box(
        modifier = Modifier
            .offset {
                IntOffset(
                    x = (x - widthPx / 2f).roundToInt(),
                    y = (y - heightPx / 2f).roundToInt(),
                )
            }
            .width(240.dp)
            .graphicsLayer {
                rotationZ = 1.6f
                scaleX = 1.04f
                scaleY = 1.04f
                shadowElevation = 18f
            },
    ) {
        Surface(
            shape = RoundedCornerShape(14.dp),
            color = MaterialTheme.colorScheme.surfaceContainerHighest,
        ) {
            Row(
                modifier = Modifier.padding(MusikaSpacing.sm),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
            ) {
                if (source != null) {
                    CoverArt(
                        artPath = source.artPath,
                        seed = source.hash.hashCode(),
                        modifier = Modifier.size(40.dp),
                        shape = RoundedCornerShape(8.dp),
                    )
                } else {
                    MiniArtwork(seed = track.id.hashCode(), size = 40.dp)
                }
                Column {
                    Text(
                        text = track.title,
                        style = MaterialTheme.typography.titleSmall,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        text = track.artist ?: "",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                    )
                }
            }
        }
    }
}

/** Height of one queue row; the reorder maths depends on it being fixed. */
val QUEUE_ROW = 60.dp
