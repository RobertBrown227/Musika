package io.github.musika.mobile.playback

import android.content.ComponentName
import android.content.Context
import android.net.Uri
import androidx.core.content.ContextCompat
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import com.google.common.util.concurrent.ListenableFuture
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/** One row of the in-app queue sheet. */
data class PlaybackQueueEntry(
    val index: Int,
    val mediaId: String,
    val title: String?,
    val artist: String?,
    val album: String?,
    val artworkUri: Uri?,
    val durationMs: Long,
)

/** Everything the mini player / Now Playing screen needs, in one snapshot. */
data class PlaybackUiState(
    val connected: Boolean = false,
    val isPlaying: Boolean = false,
    val isBuffering: Boolean = false,
    val currentMediaId: String? = null,
    val title: String? = null,
    val artist: String? = null,
    val album: String? = null,
    val artworkUri: Uri? = null,
    val durationMs: Long = 0L,
    val positionMs: Long = 0L,
    val queue: List<PlaybackQueueEntry> = emptyList(),
    val currentIndex: Int = -1,
    val shuffle: Boolean = false,
    val repeat: RepeatMode = RepeatMode.OFF,
    val hasNext: Boolean = false,
    val hasPrevious: Boolean = false,
    val error: String? = null,
)

/**
 * The UI-facing seam over Media3. Screens never touch ExoPlayer; they observe
 * [state] and call the transport/queue methods here. A MediaController is
 * created asynchronously, so calls made before [connect] completes are safe
 * no-ops (the state carries `connected = false`).
 *
 * No method starts playback unless the caller asks for it: [setQueue] defaults
 * to `play = false` and [restoreLastQueue] never plays.
 */
class PlaybackController(
    context: Context,
    private val scope: CoroutineScope,
) {
    private val appContext = context.applicationContext
    private val snapshots = PlaybackSnapshotStore(appContext)

    private val _state = MutableStateFlow(PlaybackUiState())
    val state: StateFlow<PlaybackUiState> = _state.asStateFlow()

    private var controller: MediaController? = null
    private var connectFuture: ListenableFuture<MediaController>? = null
    private var ticker: Job? = null

    private var shuffleEnabled: Boolean = false
    private var repeatMode: RepeatMode = RepeatMode.OFF

    /** Unshuffled item order, used when shuffle is turned back off. */
    private var originalItems: List<MediaItem> = emptyList()

    private val playerListener = object : Player.Listener {
        override fun onEvents(player: Player, events: Player.Events) {
            publish()
        }

        override fun onPlayerError(error: PlaybackException) {
            _state.update { it.copy(error = error.message ?: "Playback failed") }
        }
    }

    /** Idempotent; binds to the session service. */
    fun connect() {
        if (controller != null || connectFuture != null) return

        val token = SessionToken(appContext, ComponentName(appContext, PlaybackService::class.java))
        val future = MediaController.Builder(appContext, token).buildAsync()
        connectFuture = future
        future.addListener(
            {
                runCatching { future.get() }
                    .onSuccess { mediaController ->
                        controller = mediaController
                        mediaController.addListener(playerListener)

                        snapshots.load()?.let { snapshot ->
                            shuffleEnabled = snapshot.shuffle
                            repeatMode = snapshot.repeat
                            mediaController.repeatMode = repeatMode.toPlayerRepeatMode()
                        }

                        _state.update { it.copy(connected = true, error = null) }
                        publish()
                        startTicker()
                    }
                    .onFailure { error ->
                        connectFuture = null
                        _state.update {
                            it.copy(
                                connected = false,
                                error = error.message ?: "Could not connect to playback",
                            )
                        }
                    }
            },
            ContextCompat.getMainExecutor(appContext),
        )
    }

    // -- Transport -----------------------------------------------------------

    fun play() {
        controller?.play()
    }

    fun pause() {
        controller?.pause()
    }

    fun togglePlayPause() {
        val mediaController = controller ?: return
        if (mediaController.isPlaying) mediaController.pause() else mediaController.play()
    }

    fun next() {
        controller?.seekToNextMediaItem()
    }

    /**
     * Standard behaviour: past the restart threshold, previous restarts the
     * current track; before it, the queue moves back. At the first item the
     * track simply restarts.
     */
    fun previous() {
        val mediaController = controller ?: return
        if (mediaController.currentPosition > RESTART_THRESHOLD_MS) {
            mediaController.seekTo(0L)
        } else if (mediaController.currentMediaItemIndex > 0) {
            mediaController.seekToPreviousMediaItem()
        } else {
            mediaController.seekTo(0L)
        }
    }

    fun seekTo(positionMs: Long) {
        controller?.seekTo(positionMs.coerceAtLeast(0L))
    }

    /** Jump within the queue (queue sheet tap). Does not change play/pause. */
    fun seekToQueueIndex(index: Int) {
        val mediaController = controller ?: return
        if (index in 0 until mediaController.mediaItemCount) {
            mediaController.seekTo(index, 0L)
        }
    }

    fun stop() {
        val mediaController = controller ?: return
        mediaController.stop()
        mediaController.clearMediaItems()
        originalItems = emptyList()
        snapshots.clear()
        publish()
    }

    // -- Queue ---------------------------------------------------------------

    /**
     * Replaces the queue with local tracks. Missing files are dropped. When
     * [play] is false (the default) the queue is prepared and paused at
     * [positionMs] — used at launch and when restoring a session.
     */
    fun setQueue(
        tracks: List<PlaybackTrack>,
        startIndex: Int = 0,
        positionMs: Long = 0L,
        play: Boolean = false,
    ) {
        val mediaController = controller ?: return
        val requestedId = tracks.getOrNull(startIndex)?.id
        val playable = tracks.mapNotNull { track ->
            track.toMediaItemOrNull()?.let { Playable(track.id, it) }
        }
        if (playable.isEmpty()) {
            mediaController.clearMediaItems()
            originalItems = emptyList()
            publish()
            return
        }

        val start = playable.indexOfFirst { it.mediaId == requestedId }.coerceAtLeast(0)
        val machine = QueueStateMachine(
            items = playable.map { it.mediaId },
            startIndex = start,
            shuffle = shuffleEnabled,
            repeat = repeatMode,
        )
        val byId = playable.associateBy { it.mediaId }
        val ordered = machine.playOrderIds.mapNotNull { byId[it]?.item }

        originalItems = playable.map { it.item }
        mediaController.setMediaItems(ordered, machine.currentPosition, positionMs.coerceAtLeast(0L))
        mediaController.repeatMode = repeatMode.toPlayerRepeatMode()
        mediaController.prepare()
        if (play) mediaController.play() else mediaController.pause()

        publish()
        saveSnapshot()
    }

    /** Insert tracks at [index]; -1 appends. Returns how many were added. */
    fun addToQueue(tracks: List<PlaybackTrack>, index: Int = -1): Int {
        val mediaController = controller ?: return 0
        val items = tracks.mapNotNull { it.toMediaItemOrNull() }
        if (items.isEmpty()) return 0
        val at = if (index < 0) {
            mediaController.mediaItemCount
        } else {
            index.coerceIn(0, mediaController.mediaItemCount)
        }
        mediaController.addMediaItems(at, items)
        refreshOriginalOrder()
        publish()
        saveSnapshot()
        return items.size
    }

    /** Move one queue entry, keeping the current track playing. */
    fun moveQueueItem(from: Int, to: Int) {
        val mediaController = controller ?: return
        val count = mediaController.mediaItemCount
        if (from !in 0 until count || to !in 0 until count || from == to) return
        mediaController.moveMediaItem(from, to)
        refreshOriginalOrder()
        publish()
        saveSnapshot()
    }

    /** Drop one entry. The queue never empties into an invalid state. */
    fun removeQueueItem(index: Int) {
        val mediaController = controller ?: return
        if (index !in 0 until mediaController.mediaItemCount) return
        mediaController.removeMediaItem(index)
        refreshOriginalOrder()
        publish()
        saveSnapshot()
    }

    /** Remove everything after the current track. */
    fun clearUpcoming() {
        val mediaController = controller ?: return
        val current = mediaController.currentMediaItemIndex
        if (current < 0) return
        while (mediaController.mediaItemCount > current + 1) {
            mediaController.removeMediaItem(mediaController.mediaItemCount - 1)
        }
        refreshOriginalOrder()
        publish()
        saveSnapshot()
    }

    /**
     * Keep the unshuffled order in step after a queue edit.
     *
     * While shuffle is on the playing order is what the user is editing, so it
     * becomes the new unshuffled order too. Turning shuffle off then preserves
     * the order they arranged rather than resurrecting a stale one.
     */
    private fun refreshOriginalOrder() {
        val mediaController = controller ?: return
        originalItems = List(mediaController.mediaItemCount) { mediaController.getMediaItemAt(it) }
    }

    fun setShuffle(enabled: Boolean) {
        val mediaController = controller ?: return
        if (enabled == shuffleEnabled) return
        if (mediaController.mediaItemCount == 0 || originalItems.isEmpty()) {
            shuffleEnabled = enabled
            _state.update { it.copy(shuffle = enabled) }
            return
        }

        val currentId = mediaController.currentMediaItem?.mediaId
        val position = mediaController.currentPosition
        val wasPlaying = mediaController.playWhenReady

        val machine = QueueStateMachine(
            items = originalItems.map { it.mediaId },
            startIndex = originalItems.indexOfFirst { it.mediaId == currentId }.coerceAtLeast(0),
            shuffle = enabled,
            repeat = repeatMode,
        )
        val byId = originalItems.associateBy { it.mediaId }
        val ordered = machine.playOrderIds.mapNotNull { byId[it] }

        shuffleEnabled = enabled
        mediaController.setMediaItems(ordered, machine.currentPosition, position)
        mediaController.repeatMode = repeatMode.toPlayerRepeatMode()
        mediaController.prepare()
        mediaController.playWhenReady = wasPlaying

        publish()
        saveSnapshot()
    }

    fun toggleShuffle() = setShuffle(!shuffleEnabled)

    fun setRepeat(mode: RepeatMode) {
        repeatMode = mode
        controller?.repeatMode = mode.toPlayerRepeatMode()
        _state.update { it.copy(repeat = mode) }
        saveSnapshot()
    }

    fun cycleRepeat(): RepeatMode {
        val next = repeatMode.next()
        setRepeat(next)
        return next
    }

    /**
     * Restores the last queue from disk, resolving ids to tracks. Playback is
     * always paused; the caller shows "queue restored, press play". Returns
     * true when at least one track could be resolved.
     */
    fun restoreLastQueue(lookup: (mediaId: String) -> PlaybackTrack?): Boolean {
        if (controller == null) return false
        val snapshot = snapshots.load() ?: return false
        val tracks = snapshot.mediaIds.mapNotNull(lookup)
        if (tracks.isEmpty()) return false

        shuffleEnabled = snapshot.shuffle
        repeatMode = snapshot.repeat
        setQueue(
            tracks = tracks,
            startIndex = snapshot.index.coerceIn(0, tracks.lastIndex),
            positionMs = snapshot.positionMs,
            play = false,
        )
        return true
    }

    fun release() {
        saveSnapshot()
        ticker?.cancel()
        ticker = null
        controller?.removeListener(playerListener)
        if (controller != null) {
            controller?.release()
        } else {
            connectFuture?.let { MediaController.releaseFuture(it) }
        }
        controller = null
        connectFuture = null
        _state.value = PlaybackUiState()
    }

    // -- Internals -----------------------------------------------------------

    private fun startTicker() {
        ticker?.cancel()
        ticker = scope.launch {
            var ticks = 0
            while (isActive) {
                delay(if (_state.value.isPlaying) POSITION_TICK_MS else IDLE_TICK_MS)
                if (controller == null) break
                publish()
                ticks += 1
                if (ticks % SNAPSHOT_EVERY_TICKS == 0) saveSnapshot()
            }
        }
    }

    private fun publish() {
        val mediaController = controller ?: return
        val metadata = mediaController.currentMediaItem?.mediaMetadata
        val count = mediaController.mediaItemCount
        val index = mediaController.currentMediaItemIndex

        val queue = List(count) { position ->
            val item = mediaController.getMediaItemAt(position)
            val itemMetadata = item.mediaMetadata
            PlaybackQueueEntry(
                index = position,
                mediaId = item.mediaId,
                title = itemMetadata.title?.toString(),
                artist = itemMetadata.artist?.toString(),
                album = itemMetadata.albumTitle?.toString(),
                artworkUri = itemMetadata.artworkUri,
                durationMs = itemMetadata.durationMs ?: 0L,

            )
        }

        val hasNext = when {
            count == 0 -> false
            index < count - 1 -> true
            else -> repeatMode == RepeatMode.ALL
        }

        _state.update {
            it.copy(
                connected = true,
                isPlaying = mediaController.isPlaying,
                isBuffering = mediaController.playbackState == Player.STATE_BUFFERING,
                currentMediaId = mediaController.currentMediaItem?.mediaId,
                title = metadata?.title?.toString(),
                artist = metadata?.artist?.toString(),
                album = metadata?.albumTitle?.toString(),
                artworkUri = metadata?.artworkUri,
                durationMs = mediaController.duration.takeIf { duration -> duration > 0L } ?: 0L,
                positionMs = mediaController.currentPosition.coerceAtLeast(0L),
                queue = queue,
                currentIndex = if (index in 0 until count) index else -1,
                shuffle = shuffleEnabled,
                repeat = repeatMode,
                hasNext = hasNext,
                hasPrevious = index > 0,
                error = null,
            )
        }
    }

    private fun saveSnapshot() {
        val mediaController = controller ?: return
        mediaController.toSnapshot(shuffleEnabled)?.let(snapshots::save)
    }

    private data class Playable(val mediaId: String, val item: MediaItem)

    private companion object {
        const val RESTART_THRESHOLD_MS = 3_000L
        const val POSITION_TICK_MS = 500L
        const val IDLE_TICK_MS = 1_500L
        const val SNAPSHOT_EVERY_TICKS = 10
    }
}
