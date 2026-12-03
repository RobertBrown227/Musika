package io.github.musika.mobile.data

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey

@Entity(
    tableName = "albums",
    indices = [Index(value = ["album_sort"]), Index(value = ["album_artist"])],
)
data class AlbumEntity(
    /** Stable key derived from album title + album artist. */
    @PrimaryKey
    @ColumnInfo(name = "id")
    val id: String,
    @ColumnInfo(name = "album")
    val album: String,
    @ColumnInfo(name = "album_artist")
    val albumArtist: String = "",
    @ColumnInfo(name = "album_sort")
    val albumSort: String = "",
    @ColumnInfo(name = "year")
    val year: Int = 0,
    @ColumnInfo(name = "genre")
    val genre: String = "",
    @ColumnInfo(name = "track_count")
    val trackCount: Int = 0,
    @ColumnInfo(name = "duration")
    val duration: Double = 0.0,
    @ColumnInfo(name = "art_path")
    val artPath: String? = null,
    @ColumnInfo(name = "curation_updated_at")
    val curationUpdatedAt: Double = 0.0,
) {
    companion object {
        fun key(album: String, albumArtist: String): String = "$albumArtist\u0000$album"
    }
}
