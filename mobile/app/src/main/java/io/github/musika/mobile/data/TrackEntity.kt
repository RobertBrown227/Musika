package io.github.musika.mobile.data

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey

/**
 * A local track. [hash] is the SHA-256 of the original audio file and therefore
 * the stable identity across desktop and phone.
 *
 * [path] is always relative to the app-managed `Musika/` root; use
 * [LibraryStorage.resolve] before touching a file. [artPath] points at the
 * app-owned artwork cache (absolute, outside the library root).
 */
@Entity(
    tableName = "tracks",
    indices = [
        Index(value = ["album"]),
        Index(value = ["artist"]),
        Index(value = ["album_artist"]),
        Index(value = ["title"]),
        Index(value = ["title_sort"]),
        Index(value = ["path"], unique = true),
    ],
)
data class TrackEntity(
    @PrimaryKey
    @ColumnInfo(name = "hash")
    val hash: String,
    @ColumnInfo(name = "desktop_id")
    val desktopId: Long? = null,
    @ColumnInfo(name = "title")
    val title: String = "",
    @ColumnInfo(name = "artist")
    val artist: String = "",
    @ColumnInfo(name = "album")
    val album: String = "",
    @ColumnInfo(name = "album_artist")
    val albumArtist: String = "",
    @ColumnInfo(name = "track_no")
    val trackNo: Int = 0,
    @ColumnInfo(name = "disc_no")
    val discNo: Int = 0,
    @ColumnInfo(name = "year")
    val year: Int = 0,
    @ColumnInfo(name = "genre")
    val genre: String = "",
    @ColumnInfo(name = "duration")
    val duration: Double = 0.0,
    @ColumnInfo(name = "path")
    val path: String = "",
    @ColumnInfo(name = "art_path")
    val artPath: String? = null,
    @ColumnInfo(name = "lyrics")
    val lyrics: String? = null,
    @ColumnInfo(name = "rating")
    val rating: Int = 0,
    @ColumnInfo(name = "favorite")
    val favorite: Boolean = false,
    @ColumnInfo(name = "play_count")
    val playCount: Int = 0,
    @ColumnInfo(name = "last_played")
    val lastPlayed: Double = 0.0,
    @ColumnInfo(name = "curation_updated_at")
    val curationUpdatedAt: Double = 0.0,
    /** Lower-cased, article-stripped title used for library ordering. */
    @ColumnInfo(name = "title_sort")
    val titleSort: String = "",
    /** Size/mtime are a cheap reconcile cache; they are not part of the hash. */
    @ColumnInfo(name = "file_size")
    val fileSize: Long = 0L,
    @ColumnInfo(name = "file_mtime")
    val fileMtime: Long = 0L,
    @ColumnInfo(name = "imported_at")
    val importedAt: Double = 0.0,
)
