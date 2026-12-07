package io.github.musika.mobile.ui.components

import io.github.musika.mobile.data.LibraryStorage
import io.github.musika.mobile.data.TrackEntity
import io.github.musika.mobile.playback.PlaybackController
import io.github.musika.mobile.playback.PlaybackTrack
import java.io.File

/** Maps a Room row onto the player's local-file shape. */
fun TrackEntity.toPlaybackTrack(storage: LibraryStorage): PlaybackTrack? {
    val file = storage.resolve(path) ?: return null
    return PlaybackTrack(
        id = hash,
        title = title,
        artist = artist,
        album = album,
        filePath = file.absolutePath,
        artworkPath = artPath?.takeIf { File(it).isFile },
        durationMs = (duration * 1000).toLong().coerceAtLeast(0L),
    )
}

/**
 * Replaces the queue with [tracks], starting at [startHash] (or the first
 * playable track). Files that vanished since the last reconcile are skipped.
 */
fun playTracks(
    playback: PlaybackController,
    storage: LibraryStorage,
    tracks: List<TrackEntity>,
    startHash: String? = null,
    play: Boolean = true,
) {
    val playable = tracks.mapNotNull { it.toPlaybackTrack(storage) }
    if (playable.isEmpty()) return
    val start = playable.indexOfFirst { it.id == startHash }.coerceAtLeast(0)
    playback.setQueue(playable, startIndex = start, play = play)
}

fun formatDuration(ms: Long): String {
    if (ms <= 0L) return "0:00"
    val total = ms / 1000
    val hours = total / 3600
    val minutes = (total % 3600) / 60
    val seconds = total % 60
    return if (hours > 0) "%d:%02d:%02d".format(hours, minutes, seconds)
    else "%d:%02d".format(minutes, seconds)
}
