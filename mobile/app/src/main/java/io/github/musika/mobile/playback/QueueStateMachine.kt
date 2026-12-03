package io.github.musika.mobile.playback

import kotlin.random.Random

/**
 * How the player advances when the current item finishes.
 *
 * [OFF] stops at the end of the queue, [ALL] wraps to the first item and [ONE]
 * replays the current item. Explicit next/previous commands are not affected by
 * [ONE] — that is the same rule ExoPlayer uses.
 */
enum class RepeatMode {
    OFF,
    ALL,
    ONE;

    fun next(): RepeatMode = when (this) {
        OFF -> ALL
        ALL -> ONE
        ONE -> OFF
    }
}

/**
 * Pure Kotlin queue/shuffle/repeat model. It owns no player and imports nothing
 * from Android, so the ordering rules are covered by ordinary JVM unit tests.
 *
 * The controller mirrors this model in ExoPlayer: shuffle is materialised as a
 * new media-item order (rather than ExoPlayer's hidden shuffle order) so the
 * in-app queue sheet and the actual playback order agree. Repeat is mapped to
 * ExoPlayer's repeat mode because that also governs automatic advance.
 *
 * Item ids are Media3 media ids (desktop ids or file hashes). They must be
 * unique within a queue.
 */
class QueueStateMachine(
    items: List<String> = emptyList(),
    startIndex: Int = 0,
    shuffle: Boolean = false,
    repeat: RepeatMode = RepeatMode.OFF,
    private val random: Random = Random.Default,
) {
    private var originalItems: List<String> = items.toList()
    private var playOrder: List<String> = emptyList()
    private var position: Int = 0

    var repeatMode: RepeatMode = repeat
        private set

    var shuffleEnabled: Boolean = shuffle
        private set

    init {
        rebuild(startIndex)
    }

    val size: Int
        get() = playOrder.size

    val isEmpty: Boolean
        get() = playOrder.isEmpty()

    /** Index into [playOrderIds]. */
    val currentPosition: Int
        get() = position

    /** The order playback actually follows. */
    val playOrderIds: List<String>
        get() = playOrder

    /** The unshuffled order supplied to [setQueue]. */
    val originalOrderIds: List<String>
        get() = originalItems

    val currentId: String?
        get() = playOrder.getOrNull(position)

    fun indexOf(id: String): Int = playOrder.indexOf(id)

    fun setQueue(items: List<String>, startIndex: Int = 0) {
        originalItems = items.toList()
        rebuild(startIndex)
    }

    private fun rebuild(startIndex: Int) {
        if (originalItems.isEmpty()) {
            playOrder = emptyList()
            position = 0
            return
        }
        val first = startIndex.coerceIn(0, originalItems.lastIndex)
        playOrder = if (shuffleEnabled) {
            val rest = originalItems.filterIndexed { index, _ -> index != first }.shuffled(random)
            listOf(originalItems[first]) + rest
        } else {
            originalItems.toList()
        }
        position = if (shuffleEnabled) 0 else first
    }

    /**
     * Turns shuffle on or off while keeping the current item current.
     *
     * Enabling puts the current item first and shuffles the rest; disabling
     * restores the original order at the current item's natural position.
     */
    fun setShuffle(enabled: Boolean) {
        if (enabled == shuffleEnabled) return
        val current = currentId
        shuffleEnabled = enabled

        if (originalItems.isEmpty()) {
            playOrder = emptyList()
            position = 0
            return
        }

        if (enabled) {
            val rest = playOrder.filter { it != current }.shuffled(random)
            playOrder = if (current != null) listOf(current) + rest else playOrder.shuffled(random)
            position = 0
        } else {
            playOrder = originalItems.toList()
            position = current?.let { playOrder.indexOf(it) }?.takeIf { it >= 0 } ?: 0
        }
    }

    fun setRepeat(mode: RepeatMode) {
        repeatMode = mode
    }

    fun cycleRepeat(): RepeatMode = repeatMode.next().also { repeatMode = it }

    /** Moves to [index] in the play order. Returns false when out of range. */
    fun seekTo(index: Int): Boolean {
        if (index !in playOrder.indices) return false
        position = index
        return true
    }

    fun seekToId(id: String): Boolean = seekTo(indexOf(id))

    /**
     * Index to play after the current item finishes, or -1 when the queue ends.
     * With [RepeatMode.ONE] this is the current index.
     */
    fun nextIndex(): Int {
        if (playOrder.isEmpty()) return -1
        return when {
            repeatMode == RepeatMode.ONE -> position
            position < playOrder.lastIndex -> position + 1
            repeatMode == RepeatMode.ALL -> 0
            else -> -1
        }
    }

    /**
     * Index for a previous-track command. At the first item it stays on the
     * first item unless repeat-all is on, in which case it wraps to the last.
     * Callers that want "restart the current track" should check the playback
     * position first.
     */
    fun previousIndex(): Int {
        if (playOrder.isEmpty()) return -1
        return when {
            position > 0 -> position - 1
            repeatMode == RepeatMode.ALL -> playOrder.lastIndex
            else -> 0
        }
    }

    /** Applies [nextIndex]. Returns the new index, or -1 at the end. */
    fun moveNext(): Int {
        val next = nextIndex()
        if (next >= 0) position = next
        return next
    }

    /** Applies [previousIndex]. Returns the new index, or -1 when empty. */
    fun movePrevious(): Int {
        val previous = previousIndex()
        if (previous >= 0) position = previous
        return previous
    }
}
