package io.github.musika.mobile.sync

import io.github.musika.mobile.data.ArtworkStore
import io.github.musika.mobile.data.CurationMerge
import io.github.musika.mobile.data.LibraryRepository
import io.github.musika.mobile.data.LibraryStorage
import io.github.musika.mobile.data.SortNames
import io.github.musika.mobile.data.TrackEntity

/**
 * Turns a verified manifest into phone state: Room rows, artwork, lyrics and
 * playlist snapshots. File moves and deletions stay in [LibraryStorage].
 */
class ApplyContent(
    private val repository: LibraryRepository,
    private val storage: LibraryStorage,
    private val artworkStore: ArtworkStore,
) {

    /**
     * Downloads artwork the phone does not have yet. Returns hash -> absolute
     * cache path for everything available afterwards; a failed cover never
     * fails a track.
     */
    fun ensureArtwork(
        client: SyncClient,
        tracks: List<ManifestTrack>,
        artists: List<ManifestArtist> = emptyList(),
    ): Map<String, String?> {
        val result = mutableMapOf<String, String?>()
        val wanted = (tracks.map { it.artSha256 } + artists.map { it.artSha256 })
            .mapNotNull { sha -> sha?.takeIf { it.isNotBlank() } }
            .toSet()
        for (sha in wanted) {
            val cached = artworkStore.path(sha)
            if (cached != null) {
                result[sha] = cached
                continue
            }
            runCatching {
                client.openArt(sha).use { response ->
                    if (!response.isSuccessful) return@use
                    val bytes = response.body?.bytes() ?: return@use
                    artworkStore.put(bytes)
                    result[sha] = artworkStore.path(sha)
                }
            }
        }
        return result
    }

    companion object {
        /**
         * Artist portraits already on disk, keyed by artist name. Only artists
         * whose image the phone holds are returned, so a missing photo keeps the
         * monogram fallback instead of a blank tile.
         */
        fun artistArt(
            artists: List<ManifestArtist>,
            artwork: Map<String, String?>,
        ): Map<String, String> {
            val result = mutableMapOf<String, String>()
            for (artist in artists) {
                if (artist.name.isBlank()) continue
                val path = artist.artSha256?.let { artwork[it] } ?: continue
                result[artist.name] = path
            }
            return result
        }

        /** One manifest track as a Room row, preserving phone-only history. */
        fun toEntity(
            track: ManifestTrack,
            existing: TrackEntity?,
            artwork: Map<String, String?>,
        ): TrackEntity {
            val artPath = track.artSha256?.let { artwork[it] }
            // Curation is last-write-wins: a local rating/favourite edited since
            // the manifest was built must survive the apply and go back in the
            // report, so only a newer desktop stamp overwrites it.
            val localStamp = existing?.curationUpdatedAt ?: 0.0
            val remoteWins = existing == null || track.curationUpdatedAt >= localStamp
            return TrackEntity(
                hash = track.sha256,
                desktopId = track.id,
                title = track.title,
                artist = track.artist.orEmpty(),
                album = track.album.orEmpty(),
                albumArtist = track.albumArtist ?: track.artist.orEmpty(),
                trackNo = track.trackNo ?: 0,
                discNo = track.discNo ?: 0,
                year = track.year ?: 0,
                genre = track.genre.orEmpty(),
                duration = track.duration ?: 0.0,
                path = track.path,
                artPath = artPath ?: existing?.artPath,
                lyrics = track.lyrics?.synced ?: track.lyrics?.plain ?: existing?.lyrics,
                rating = if (remoteWins) track.rating else existing!!.rating,
                favorite = if (remoteWins) track.favorite else existing!!.favorite,
                playCount = existing?.playCount ?: 0,
                lastPlayed = existing?.lastPlayed ?: 0.0,
                curationUpdatedAt = maxOf(localStamp, track.curationUpdatedAt),
                titleSort = SortNames.key(track.title),
                fileSize = track.size,
                fileMtime = 0L,
                importedAt = existing?.importedAt ?: CurationMerge.stamp(),
            )
        }
    }

    /** Materialised playlist snapshots, in manifest order. */
    suspend fun applyPlaylists(manifest: SyncManifest): Int {
        var applied = 0
        for (playlist in manifest.playlists) {
            if (playlist.name.isBlank()) continue
            val id = repository.createPlaylist(playlist.name, playlist.smart)
            repository.replacePlaylistTracks(id, playlist.hashes)
            applied += 1
        }
        return applied
    }

    /**
     * Removes rows (and files) no longer in the manifest.
     *
     * Only called after a complete manifest transfer. Files are moved to
     * `.trash` (pruned after seven days) and only inside the app-managed root;
     * a path still referenced by a kept track is left alone.
     */
    suspend fun removeStale(manifest: SyncManifest): RemovalResult {
        val keepHashes = manifest.tracks.mapTo(HashSet()) { it.sha256 }
        val keepPaths = manifest.tracks.mapTo(HashSet()) { it.path }
        var removed = 0
        var bytes = 0L
        for (track in repository.allTracks()) {
            if (track.hash in keepHashes) continue
            if (track.path !in keepPaths) {
                val file = storage.resolve(track.path)
                bytes += file?.length() ?: 0
                storage.moveToTrash(track.path)
            }
            repository.database.trackDao().deleteByPath(track.path)
            removed += 1
        }
        if (removed > 0) storage.pruneTrash()
        return RemovalResult(removed = removed, bytes = bytes)
    }

    data class RemovalResult(val removed: Int, val bytes: Long)
}
