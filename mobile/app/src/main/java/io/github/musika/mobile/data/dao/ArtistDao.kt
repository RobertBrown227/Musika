package io.github.musika.mobile.data.dao

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import io.github.musika.mobile.data.ArtistEntity

@Dao
interface ArtistDao {

    @Query("SELECT * FROM artists ORDER BY sort_name COLLATE NOCASE, name COLLATE NOCASE LIMIT :limit OFFSET :offset")
    suspend fun page(limit: Int, offset: Int): List<ArtistEntity>

    @Query("SELECT COUNT(*) FROM artists")
    suspend fun count(): Int

    @Query("SELECT * FROM artists")
    suspend fun all(): List<ArtistEntity>

    @Query("SELECT * FROM artists WHERE name = :name")
    suspend fun byName(name: String): ArtistEntity?

    @Query(
        "SELECT * FROM artists WHERE name LIKE :pattern " +
            "ORDER BY sort_name COLLATE NOCASE LIMIT :limit OFFSET :offset",
    )
    suspend fun searchPage(pattern: String, limit: Int, offset: Int): List<ArtistEntity>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(artists: List<ArtistEntity>)

    @Query("DELETE FROM artists")
    suspend fun deleteAll()

    @Query("UPDATE artists SET favorite = :favorite, curation_updated_at = :updatedAt WHERE name = :name")
    suspend fun updateFavorite(name: String, favorite: Boolean, updatedAt: Double)
}
