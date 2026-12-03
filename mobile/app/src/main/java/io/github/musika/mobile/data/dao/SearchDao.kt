package io.github.musika.mobile.data.dao

import androidx.room.Dao
import androidx.room.Query
import androidx.room.Upsert
import io.github.musika.mobile.data.SearchHit
import io.github.musika.mobile.data.SyncStateEntity

@Dao
interface SearchDao {

    /**
     * Cross-entity search. The columns of every arm line up (`kind`, `id`,
     * `title`, `subtitle`, `art_path`) so one paged query feeds the UI.
     */
    @Query(
        "SELECT 'track' AS kind, t.hash AS id, t.title AS title, t.artist AS subtitle, " +
            "t.art_path AS art_path FROM tracks t " +
            "WHERE t.title LIKE :pattern OR t.artist LIKE :pattern OR t.album LIKE :pattern " +
            "UNION ALL " +
            "SELECT 'album' AS kind, a.id AS id, a.album AS title, a.album_artist AS subtitle, " +
            "a.art_path AS art_path FROM albums a " +
            "WHERE a.album LIKE :pattern OR a.album_artist LIKE :pattern " +
            "UNION ALL " +
            "SELECT 'artist' AS kind, ar.name AS id, ar.name AS title, NULL AS subtitle, " +
            "ar.art_path AS art_path FROM artists ar WHERE ar.name LIKE :pattern " +
            "UNION ALL " +
            "SELECT 'playlist' AS kind, CAST(p.id AS TEXT) AS id, p.name AS title, " +
            "NULL AS subtitle, NULL AS art_path FROM playlists p WHERE p.name LIKE :pattern " +
            "ORDER BY title COLLATE NOCASE LIMIT :limit OFFSET :offset",
    )
    suspend fun search(pattern: String, limit: Int, offset: Int): List<SearchHit>

    @Query(
        "SELECT COUNT(*) FROM (" +
            "SELECT t.hash FROM tracks t WHERE t.title LIKE :pattern OR t.artist LIKE :pattern OR t.album LIKE :pattern " +
            "UNION ALL SELECT a.id FROM albums a WHERE a.album LIKE :pattern OR a.album_artist LIKE :pattern " +
            "UNION ALL SELECT ar.name FROM artists ar WHERE ar.name LIKE :pattern " +
            "UNION ALL SELECT CAST(p.id AS TEXT) FROM playlists p WHERE p.name LIKE :pattern)",
    )
    suspend fun searchCount(pattern: String): Int
}

@Dao
interface SyncStateDao {

    @Query("SELECT * FROM sync_state WHERE id = ${SyncStateEntity.SINGLETON_ID}")
    suspend fun get(): SyncStateEntity?

    @Upsert
    suspend fun upsert(state: SyncStateEntity)

    @Query("DELETE FROM sync_state")
    suspend fun clear()
}
