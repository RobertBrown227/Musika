package io.github.musika.mobile.data

import android.media.MediaMetadataRetriever
import java.io.File

/** Tag values extracted from one audio file. */
data class TagData(
    val title: String = "",
    val artist: String = "",
    val album: String = "",
    val albumArtist: String = "",
    val trackNo: Int = 0,
    val discNo: Int = 0,
    val year: Int = 0,
    val genre: String = "",
    val durationMs: Long = 0L,
    val lyrics: String? = null,
    val artPath: String? = null,
)

/** Abstraction so the reconcile loop is testable without Android media APIs. */
interface TagReader {
    fun read(file: File): TagData
}

/**
 * Reads tags and embedded artwork with the platform
 * [MediaMetadataRetriever]; no extra dependency is required.
 */
class AndroidTagReader(private val artworkCache: ArtworkCache) : TagReader {

    override fun read(file: File): TagData {
        val retriever = MediaMetadataRetriever()
        return try {
            retriever.setDataSource(file.absolutePath)
            val title = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_TITLE).orEmpty()
            val artist = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ARTIST).orEmpty()
            val album = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ALBUM).orEmpty()
            val albumArtist =
                retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ALBUMARTIST).orEmpty()
            val track = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_CD_TRACK_NUMBER)
            val disc = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DISC_NUMBER)
            val year = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_YEAR)
                ?: retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DATE)
            val genre = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_GENRE).orEmpty()
            val duration = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)
            val picture = retriever.embeddedPicture

            TagData(
                title = title,
                artist = artist,
                album = album,
                albumArtist = albumArtist.ifBlank { artist },
                trackNo = leadingNumber(track),
                discNo = leadingNumber(disc),
                year = leadingNumber(year),
                genre = genre,
                durationMs = duration?.toLongOrNull() ?: 0L,
                artPath = picture?.let { artworkCache.put(it) },
            )
        } catch (_: Exception) {
            TagData()
        } finally {
            runCatching { retriever.release() }
        }
    }

    private fun leadingNumber(value: String?): Int {
        if (value.isNullOrBlank()) return 0
        val match = Regex("\\d+").find(value) ?: return 0
        return match.value.toIntOrNull() ?: 0
    }
}
