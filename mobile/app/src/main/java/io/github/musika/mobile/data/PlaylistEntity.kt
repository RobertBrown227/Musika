package io.github.musika.mobile.data

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.ForeignKey
import androidx.room.Index
import androidx.room.PrimaryKey

@Entity(
    tableName = "playlists",
    indices = [Index(value = ["name"], unique = true)],
)
data class PlaylistEntity(
    @PrimaryKey(autoGenerate = true)
    @ColumnInfo(name = "id")
    val id: Long = 0L,
    @ColumnInfo(name = "name")
    val name: String,
    /** Smart playlists arrive as materialised snapshots on the phone. */
    @ColumnInfo(name = "smart")
    val smart: Boolean = false,
    @ColumnInfo(name = "created_at")
    val createdAt: Double = 0.0,
    @ColumnInfo(name = "updated_at")
    val updatedAt: Double = 0.0,
    @ColumnInfo(name = "curation_updated_at")
    val curationUpdatedAt: Double = 0.0,
)

@Entity(
    tableName = "playlist_tracks",
    indices = [
        Index(value = ["playlist_id", "position"]),
        Index(value = ["track_hash"]),
    ],
    foreignKeys = [
        ForeignKey(
            entity = PlaylistEntity::class,
            parentColumns = ["id"],
            childColumns = ["playlist_id"],
            onDelete = ForeignKey.CASCADE,
        ),
        ForeignKey(
            entity = TrackEntity::class,
            parentColumns = ["hash"],
            childColumns = ["track_hash"],
            onDelete = ForeignKey.CASCADE,
        ),
    ],
)
data class PlaylistTrackEntity(
    @PrimaryKey(autoGenerate = true)
    @ColumnInfo(name = "id")
    val id: Long = 0L,
    @ColumnInfo(name = "playlist_id")
    val playlistId: Long,
    @ColumnInfo(name = "track_hash")
    val trackHash: String,
    @ColumnInfo(name = "position")
    val position: Int,
)
