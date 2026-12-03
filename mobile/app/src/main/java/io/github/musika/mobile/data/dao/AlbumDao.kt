package io.github.musika.mobile.data.dao

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import io.github.musika.mobile.data.AlbumEntity

@Dao
interface AlbumDao {

    @Query("SELECT * FROM albums ORDER BY album_sort COLLATE NOCASE, album COLLATE NOCASE LIMIT :limit OFFSET :offset")
    suspend fun page(limit: Int, offset: Int): List<AlbumEntity>

    @Query("SELECT COUNT(*) FROM albums")
    suspend fun count(): Int

    @Query("SELECT * FROM albums")
    suspend fun all(): List<AlbumEntity>

    @Query("SELECT * FROM albums WHERE id = :id")
    suspend fun byId(id: String): AlbumEntity?

    @Query(
        "SELECT * FROM albums WHERE album LIKE :pattern OR album_artist LIKE :pattern " +
            "ORDER BY album_sort COLLATE NOCASE LIMIT :limit OFFSET :offset",
    )
    suspend fun searchPage(pattern: String, limit: Int, offset: Int): List<AlbumEntity>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(albums: List<AlbumEntity>)

    @Query("DELETE FROM albums")
    suspend fun deleteAll()

    @Query("UPDATE albums SET curation_updated_at = :updatedAt WHERE id = :id")
    suspend fun touch(id: String, updatedAt: Double)
}
