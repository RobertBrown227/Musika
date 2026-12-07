package io.github.musika.mobile.data

import androidx.paging.PagingSource
import androidx.room.withTransaction
import io.github.musika.mobile.data.dao.PlaylistArt

/** Normalised sort keys, shared by the importer and the aggregate rebuild. */
object SortNames {

    private val leadingArticle = Regex("^(the|a|an)\\s+", RegexOption.IGNORE_CASE)

    fun key(value: String): String =
        leadingArticle.replace(value.trim(), "").lowercase()

    fun artist(value: String): String = key(value)

    fun album(value: String): String = key(value)
}

/**
 * The single read/write surface over Room. All file handling belongs to
 * [LibraryStorage]; this class only ever sees relative paths and hashes.
 */
class LibraryRepository(val database: MusikaDatabase) {

    private val tracks = database.trackDao()
    private val albums = database.albumDao()
    private val artists = database.artistDao()
    private val playlists = database.playlistDao()
    private val searchDao = database.searchDao()
    private val syncStateDao = database.syncStateDao()

    // ---------------------------------------------------------------- paging

    fun pagedTracks(): PagingSource<Int, TrackEntity> =
        OffsetPagingSource(counter = { tracks.count() }) { limit, offset -> tracks.page(limit, offset) }

    fun pagedAlbums(): PagingSource<Int, AlbumEntity> =
        OffsetPagingSource(counter = { albums.count() }) { limit, offset -> albums.page(limit, offset) }

    fun pagedArtists(): PagingSource<Int, ArtistEntity> =
        OffsetPagingSource(counter = { artists.count() }) { limit, offset -> artists.page(limit, offset) }

    fun pagedPlaylists(): PagingSource<Int, PlaylistEntity> =
        OffsetPagingSource(counter = { playlists.count() }) { limit, offset -> playlists.page(limit, offset) }

    fun pagedPlaylistTracks(playlistId: Long): PagingSource<Int, TrackEntity> =
        OffsetPagingSource(counter = { playlists.trackCount(playlistId) }) { limit, offset ->
            playlists.tracksPage(playlistId, limit, offset)
        }

    /** Cross-entity search over songs, albums, artists and playlists. */
    fun search(query: String): PagingSource<Int, SearchHit> {
        val pattern = "%${query.trim()}%"
        return OffsetPagingSource(counter = { searchDao.searchCount(pattern) }) { limit, offset ->
            searchDao.search(pattern, limit, offset)
        }
    }

    // --------------------------------------------------------------- details

    suspend fun track(hash: String): TrackEntity? = tracks.byHash(hash)
    suspend fun trackByPath(path: String): TrackEntity? = tracks.byPath(path)
    suspend fun allTracks(): List<TrackEntity> = tracks.all()
    suspend fun tracksByPath(): Map<String, TrackEntity> = tracks.all().associateBy { it.path }

    suspend fun album(id: String): AlbumEntity? = albums.byId(id)
    suspend fun albumTracks(id: String): List<TrackEntity> {
        val album = albums.byId(id) ?: return emptyList()
        return tracks.forAlbum(album.album, album.albumArtist)
    }

    suspend fun artist(name: String): ArtistEntity? = artists.byName(name)

    // ------------------------------------------------------------- home shelves

    /** Most recently played tracks, newest first. Empty on a fresh install. */
    suspend fun recentlyPlayed(limit: Int = 8): List<TrackEntity> =
        tracks.recentlyPlayed(limit)

    /** Artists the desktop sent a portrait for, busiest first. */
    suspend fun artistsWithArt(limit: Int = 12): List<ArtistEntity> =
        artists.withArt(limit)

    /** Albums in the order their newest track arrived on the phone. */
    suspend fun recentlyAddedAlbums(limit: Int = 12): List<AlbumEntity> =
        tracks.recentAlbumKeys(limit).mapNotNull { key ->
            albums.byId(AlbumEntity.key(key.album, key.albumArtist))
        }

    /** Cover paths for a set of track hashes; the queue only stores ids. */
    suspend fun artByHash(hashes: Collection<String>): Map<String, String> {
        if (hashes.isEmpty()) return emptyMap()
        return tracks.artFor(hashes.toList())
            .mapNotNull { row -> row.artPath?.takeIf { it.isNotBlank() }?.let { row.hash to it } }
            .toMap()
    }

    /** The first cover a playlist can show, or null when it has none yet. */
    suspend fun playlistCover(playlistId: Long): String? =
        playlists.playlistArt(playlistId).firstOrNull { !it.artPath.isNullOrBlank() }?.artPath

    /** Library size for the home header; real rows, not an estimate. */
    suspend fun trackCount(): Int = tracks.count()
    suspend fun artistTracks(name: String): List<TrackEntity> = tracks.forArtist(name)

    suspend fun playlist(id: Long): PlaylistEntity? = playlists.byId(id)
    suspend fun playlistTracks(id: Long): List<TrackEntity> = playlists.tracks(id)
    suspend fun allPlaylists(): List<PlaylistEntity> = playlists.all()
    suspend fun playlistArt(id: Long): List<PlaylistArt> = playlists.playlistArt(id)

    // -------------------------------------------------------------- curation

    /** Local edit: stamps `curation_updated_at` so sync can report it. */
    suspend fun setRating(hash: String, rating: Int, now: Double = CurationMerge.stamp()) {
        tracks.updateRating(hash, rating.coerceIn(0, 5), now)
    }

    suspend fun setFavorite(hash: String, favorite: Boolean, now: Double = CurationMerge.stamp()) {
        tracks.updateFavorite(hash, favorite, now)
    }

    suspend fun setArtistFavorite(name: String, favorite: Boolean, now: Double = CurationMerge.stamp()) {
        artists.updateFavorite(name, favorite, now)
    }

    /** A completed local listen; also stamps the curation timestamp. */
    suspend fun recordPlay(hash: String, playedAt: Double = CurationMerge.stamp()) {
        tracks.incrementPlayCount(hash, playedAt, playedAt)
    }

    /** Sync merge path: play stats are max/newer rather than additive. */
    suspend fun applyPlayStats(hash: String, playCount: Int, lastPlayed: Double, now: Double = CurationMerge.stamp()) {
        val local = tracks.byHash(hash) ?: return
        tracks.setPlayStats(
            hash = hash,
            playCount = CurationMerge.mergePlayCount(local.playCount, playCount),
            lastPlayed = CurationMerge.mergeLastPlayed(local.lastPlayed, lastPlayed),
            updatedAt = now,
        )
    }

    suspend fun setLyrics(hash: String, lyrics: String?) {
        val local = tracks.byHash(hash) ?: return
        tracks.upsert(local.copy(lyrics = lyrics))
    }

    suspend fun setArt(hash: String, artPath: String?) {
        val local = tracks.byHash(hash) ?: return
        tracks.upsert(local.copy(artPath = artPath))
    }

    // -------------------------------------------------------------- playlists

    suspend fun createPlaylist(name: String, smart: Boolean = false, now: Double = CurationMerge.stamp()): Long {
        playlists.byName(name)?.let { return it.id }
        return playlists.upsert(
            PlaylistEntity(name = name, smart = smart, createdAt = now, updatedAt = now, curationUpdatedAt = now),
        )
    }

    suspend fun replacePlaylistTracks(playlistId: Long, hashes: List<String>, now: Double = CurationMerge.stamp()) {
        database.withTransaction {
            playlists.clearTracks(playlistId)
            playlists.insertTracks(
                hashes.mapIndexed { index, hash ->
                    PlaylistTrackEntity(playlistId = playlistId, trackHash = hash, position = index)
                },
            )
            playlists.upsert(
                (playlists.byId(playlistId) ?: return@withTransaction).copy(
                    updatedAt = now,
                    curationUpdatedAt = now,
                ),
            )
        }
    }

    suspend fun appendToPlaylist(playlistId: Long, hashes: List<String>, now: Double = CurationMerge.stamp()) {
        database.withTransaction {
            val start = playlists.maxPosition(playlistId) + 1
            playlists.insertTracks(
                hashes.mapIndexed { index, hash ->
                    PlaylistTrackEntity(playlistId = playlistId, trackHash = hash, position = start + index)
                },
            )
            playlists.byId(playlistId)?.let { playlists.upsert(it.copy(updatedAt = now, curationUpdatedAt = now)) }
        }
    }

    suspend fun removeFromPlaylist(playlistId: Long, hash: String) {
        playlists.removeTrack(playlistId, hash)
    }

    /** Deletes the playlist row only; audio files are never touched. */
    suspend fun deletePlaylist(id: Long) {
        playlists.delete(id)
    }

    // --------------------------------------------------------------- scanning

    /**
     * Apply one reconcile pass atomically: upsert every scanned track, drop
     * rows whose files vanished, then rebuild album/artist aggregates.
     */
    suspend fun applyScan(scanned: List<TrackEntity>, presentPaths: Collection<String>) {
        database.withTransaction {
            val present = presentPaths.toHashSet()
            // Delete row-by-row instead of a giant `NOT IN (…)` list: a 9k-track
            // library would otherwise exceed SQLite's bind-variable limit.
            tracks.all()
                .filter { it.path !in present }
                .forEach { tracks.deleteByPath(it.path) }
            if (scanned.isNotEmpty()) tracks.upsertAll(scanned)
            rebuildAggregatesLocked()
        }
    }

    /** Point artist rows at their downloaded portraits, keyed by artist name. */
    suspend fun applyArtistArt(paths: Map<String, String>) {
        if (paths.isEmpty()) return
        database.withTransaction {
            for ((name, path) in paths) artists.updateArt(name, path)
        }
    }

    /** Rebuild derived album/artist rows from tracks, preserving favourites. */
    suspend fun rebuildAggregates() {
        database.withTransaction { rebuildAggregatesLocked() }
    }

    private suspend fun rebuildAggregatesLocked() {
        val oldAlbums = albums.all().associateBy { it.id }
        val albumRows = tracks.albumAggregates().map { row ->
            val id = AlbumEntity.key(row.album, row.albumArtist)
            val previous = oldAlbums[id]
            AlbumEntity(
                id = id,
                album = row.album,
                albumArtist = row.albumArtist,
                albumSort = SortNames.album(row.album),
                year = row.year,
                genre = row.genre,
                trackCount = row.trackCount,
                duration = row.duration,
                artPath = row.artPath ?: previous?.artPath,
                curationUpdatedAt = maxOf(row.curationUpdatedAt, previous?.curationUpdatedAt ?: 0.0),
            )
        }
        albums.deleteAll()
        if (albumRows.isNotEmpty()) albums.upsertAll(albumRows)

        val oldArtists = artists.all().associateBy { it.name }
        val artistRows = tracks.artistAggregates().map { row ->
            val previous = oldArtists[row.name]
            ArtistEntity(
                name = row.name,
                sortName = SortNames.artist(row.name),
                albumCount = row.albumCount,
                trackCount = row.trackCount,
                artPath = row.artPath ?: previous?.artPath,
                favorite = previous?.favorite ?: false,
                curationUpdatedAt = maxOf(row.curationUpdatedAt, previous?.curationUpdatedAt ?: 0.0),
            )
        }
        artists.deleteAll()
        if (artistRows.isNotEmpty()) artists.upsertAll(artistRows)
    }

    // -------------------------------------------------------------- sync state

    suspend fun syncState(): SyncStateEntity? = syncStateDao.get()

    suspend fun saveSyncState(state: SyncStateEntity) = syncStateDao.upsert(state)

    suspend fun lastSyncAt(): Double = syncStateDao.get()?.lastSyncAt ?: 0.0
}
