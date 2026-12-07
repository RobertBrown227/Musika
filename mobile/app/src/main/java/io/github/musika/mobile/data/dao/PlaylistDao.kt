package io.github.musika.mobile.data.dao

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import androidx.room.Upsert
import io.github.musika.mobile.data.PlaylistEntity
import io.github.musika.mobile.data.PlaylistTrackEntity
import io.github.musika.mobile.data.TrackEntity

@Dao
interface PlaylistDao {

    @Query("SELECT * FROM playlists ORDER BY name COLLATE NOCASE LIMIT :limit OFFSET :offset")
    suspend fun page(limit: Int, offset: Int): List<PlaylistEntity>

    @Query("SELECT COUNT(*) FROM playlists")
    suspend fun count(): Int

    @Query("SELECT * FROM playlists ORDER BY name COLLATE NOCASE")
    suspend fun all(): List<PlaylistEntity>

    @Query("SELECT * FROM playlists WHERE id = :id")
    suspend fun byId(id: Long): PlaylistEntity?

    @Query("SELECT * FROM playlists WHERE name = :name LIMIT 1")
    suspend fun byName(name: String): PlaylistEntity?

    @Upsert
    suspend fun upsert(playlist: PlaylistEntity): Long

    @Query("DELETE FROM playlists WHERE id = :id")
    suspend fun delete(id: Long)

    @Query("DELETE FROM playlists")
    suspend fun deleteAll()

    @Query("UPDATE playlists SET name = :name, updated_at = :updatedAt WHERE id = :id")
    suspend fun rename(id: Long, name: String, updatedAt: Double)

    @Query(
        "SELECT t.* FROM tracks t INNER JOIN playlist_tracks pt ON pt.track_hash = t.hash " +
            "WHERE pt.playlist_id = :playlistId ORDER BY pt.position",
    )
    suspend fun tracks(playlistId: Long): List<TrackEntity>

    @Query(
        "SELECT t.* FROM tracks t INNER JOIN playlist_tracks pt ON pt.track_hash = t.hash " +
            "WHERE pt.playlist_id = :playlistId ORDER BY pt.position LIMIT :limit OFFSET :offset",
    )
    suspend fun tracksPage(playlistId: Long, limit: Int, offset: Int): List<TrackEntity>

    @Query("SELECT COUNT(*) FROM playlist_tracks WHERE playlist_id = :playlistId")
    suspend fun trackCount(playlistId: Long): Int

    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun insertTracks(entries: List<PlaylistTrackEntity>)

    @Query("DELETE FROM playlist_tracks WHERE playlist_id = :playlistId")
    suspend fun clearTracks(playlistId: Long)

    @Query(
        "DELETE FROM playlist_tracks WHERE playlist_id = :playlistId AND track_hash = :hash",
    )
    suspend fun removeTrack(playlistId: Long, hash: String)

    @Query("SELECT COALESCE(MAX(position), -1) FROM playlist_tracks WHERE playlist_id = :playlistId")
    suspend fun maxPosition(playlistId: Long): Int

    @Query(
        "SELECT DISTINCT t.album AS album, t.album_artist AS albumArtist, t.art_path AS artPath " +
            "FROM tracks t INNER JOIN playlist_tracks pt ON pt.track_hash = t.hash " +
            "WHERE pt.playlist_id = :playlistId",
    )
    suspend fun playlistArt(playlistId: Long): List<PlaylistArt>
}

data class PlaylistArt(
    val album: String?,
    val albumArtist: String?,
    val artPath: String?,
)
