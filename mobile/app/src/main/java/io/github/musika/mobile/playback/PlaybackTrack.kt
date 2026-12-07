package io.github.musika.mobile.playback

import android.net.Uri
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import java.io.File

/**
 * A playable local track, independent of the Room entities (the data layer
 * lands separately). The UI maps its rows onto this shape before handing them
 * to [PlaybackController].
 *
 * [id] becomes the Media3 media id and must be stable and unique — use the
 * desktop track id or the file hash.
 */
data class PlaybackTrack(
    val id: String,
    val title: String,
    val artist: String? = null,
    val album: String? = null,
    val filePath: String,
    val artworkPath: String? = null,
    val durationMs: Long = 0L,
) {
    val file: File get() = File(filePath)

    /** False when the synced file has been deleted or never arrived. */
    fun isPlayable(): Boolean = file.isFile
}

/**
 * Builds Media3 items for local playback only. Missing files are skipped rather
 * than turned into broken queue entries; artwork is included only when the
 * cover file still exists.
 */
object LocalMediaItems {
    fun fromTracks(tracks: List<PlaybackTrack>): List<MediaItem> =
        tracks.mapNotNull { it.toMediaItemOrNull() }

    fun fromTrack(track: PlaybackTrack): MediaItem? = track.toMediaItemOrNull()
}

fun PlaybackTrack.toMediaItemOrNull(): MediaItem? {
    val audio = file
    if (!audio.isFile) return null

    val artworkUri = artworkPath
        ?.takeIf { it.isNotBlank() }
        ?.let(::File)
        ?.takeIf { it.isFile }
        ?.let(Uri::fromFile)

    val metadata = MediaMetadata.Builder()
        .setTitle(title)
        .setArtist(artist)
        .setAlbumTitle(album)
        .setArtworkUri(artworkUri)
        .setDurationMs(durationMs.takeIf { it > 0L })
        .build()

    return MediaItem.Builder()
        .setMediaId(id)
        .setUri(Uri.fromFile(audio))
        .setMediaMetadata(metadata)
        .build()
}
