package io.github.musika.mobile.data.dao

import androidx.room.ColumnInfo
import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import io.github.musika.mobile.data.TrackEntity

/** Aggregate projection used to rebuild the album table after a scan. */
data class AlbumAggregate(
    @ColumnInfo(name = "album") val album: String,
    @ColumnInfo(name = "albumArtist") val albumArtist: String,
    @ColumnInfo(name = "year") val year: Int,
    @ColumnInfo(name = "genre") val genre: String,
    @ColumnInfo(name = "trackCount") val trackCount: Int,
    @ColumnInfo(name = "duration") val duration: Double,
    @ColumnInfo(name = "artPath") val artPath: String?,
    @ColumnInfo(name = "curationUpdatedAt") val curationUpdatedAt: Double,
)

/** Aggregate projection used to rebuild the artist table after a scan. */
data class ArtistAggregate(
    @ColumnInfo(name = "name") val name: String,
    @ColumnInfo(name = "trackCount") val trackCount: Int,
    @ColumnInfo(name = "albumCount") val albumCount: Int,
    @ColumnInfo(name = "artPath") val artPath: String?,
    @ColumnInfo(name = "curationUpdatedAt") val curationUpdatedAt: Double,
)

/** Hash to cover path, for lists that only know a track id (the queue). */
data class TrackArt(
    @ColumnInfo(name = "hash") val hash: String,
    @ColumnInfo(name = "art_path") val artPath: String?,
)

/** Album identity for the "recently added" shelf, in import order. */
data class RecentAlbumKey(
    @ColumnInfo(name = "album") val album: String,
    @ColumnInfo(name = "album_artist") val albumArtist: String,
)

@Dao
interface TrackDao {

    @Query("SELECT * FROM tracks ORDER BY title_sort COLLATE NOCASE, title COLLATE NOCASE LIMIT :limit OFFSET :offset")
    suspend fun page(limit: Int, offset: Int): List<TrackEntity>

    @Query("SELECT COUNT(*) FROM tracks")
    suspend fun count(): Int

    @Query("SELECT hash, art_path FROM tracks WHERE hash IN (:hashes)")
    suspend fun artFor(hashes: List<String>): List<TrackArt>

    @Query("SELECT * FROM tracks WHERE last_played > 0 ORDER BY last_played DESC LIMIT :limit")
    suspend fun recentlyPlayed(limit: Int): List<TrackEntity>

    @Query(
        "SELECT album, album_artist, MAX(imported_at) AS newest_at FROM tracks " +
            "GROUP BY album, album_artist ORDER BY newest_at DESC LIMIT :limit",
    )
    suspend fun recentAlbumKeys(limit: Int): List<RecentAlbumKey>

    @Query("SELECT * FROM tracks")
    suspend fun all(): List<TrackEntity>

    @Query("SELECT * FROM tracks WHERE hash = :hash")
    suspend fun byHash(hash: String): TrackEntity?

    @Query("SELECT * FROM tracks WHERE path = :path LIMIT 1")
    suspend fun byPath(path: String): TrackEntity?

    @Query("SELECT * FROM tracks WHERE album = :album AND album_artist = :albumArtist ORDER BY disc_no, track_no, title COLLATE NOCASE")
    suspend fun forAlbum(album: String, albumArtist: String): List<TrackEntity>

    @Query(
        "SELECT * FROM tracks WHERE artist = :artist OR album_artist = :artist " +
            "ORDER BY album, disc_no, track_no, title COLLATE NOCASE",
    )
    suspend fun forArtist(artist: String): List<TrackEntity>

    @Query(
        "SELECT * FROM tracks WHERE title LIKE :pattern OR artist LIKE :pattern " +
            "OR album LIKE :pattern ORDER BY title_sort COLLATE NOCASE, title COLLATE NOCASE " +
            "LIMIT :limit OFFSET :offset",
    )
    suspend fun searchPage(pattern: String, limit: Int, offset: Int): List<TrackEntity>

    @Query(
        "SELECT COUNT(*) FROM tracks WHERE title LIKE :pattern OR artist LIKE :pattern " +
            "OR album LIKE :pattern",
    )
    suspend fun searchCount(pattern: String): Int

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(track: TrackEntity)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(tracks: List<TrackEntity>)

    @Query("DELETE FROM tracks WHERE path = :path")
    suspend fun deleteByPath(path: String): Int

    @Query("DELETE FROM tracks")
    suspend fun deleteAll()

    @Query("UPDATE tracks SET rating = :rating, curation_updated_at = :updatedAt WHERE hash = :hash")
    suspend fun updateRating(hash: String, rating: Int, updatedAt: Double)

    @Query("UPDATE tracks SET favorite = :favorite, curation_updated_at = :updatedAt WHERE hash = :hash")
    suspend fun updateFavorite(hash: String, favorite: Boolean, updatedAt: Double)

    @Query(
        "UPDATE tracks SET play_count = play_count + 1, last_played = :playedAt, " +
            "curation_updated_at = :updatedAt WHERE hash = :hash",
    )
    suspend fun incrementPlayCount(hash: String, playedAt: Double, updatedAt: Double)

    /** Merge path for sync: server values replace local stats. */
    @Query(
        "UPDATE tracks SET play_count = :playCount, last_played = :lastPlayed, " +
            "curation_updated_at = :updatedAt WHERE hash = :hash",
    )
    suspend fun setPlayStats(hash: String, playCount: Int, lastPlayed: Double, updatedAt: Double)

    @Query(
        "SELECT album AS album, album_artist AS albumArtist, MIN(year) AS year, " +
            "MIN(genre) AS genre, COUNT(*) AS trackCount, COALESCE(SUM(duration), 0.0) AS duration, " +
            "MIN(art_path) AS artPath, MAX(curation_updated_at) AS curationUpdatedAt " +
            "FROM tracks WHERE album != '' GROUP BY album, album_artist",
    )
    suspend fun albumAggregates(): List<AlbumAggregate>

    @Query(
        "SELECT artist AS name, COUNT(*) AS trackCount, COUNT(DISTINCT album) AS albumCount, " +
            "MIN(art_path) AS artPath, MAX(curation_updated_at) AS curationUpdatedAt " +
            "FROM tracks WHERE artist != '' GROUP BY artist",
    )
    suspend fun artistAggregates(): List<ArtistAggregate>
}
