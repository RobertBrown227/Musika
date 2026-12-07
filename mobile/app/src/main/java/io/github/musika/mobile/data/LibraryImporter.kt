package io.github.musika.mobile.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File

data class ReconcileReport(
    val scanned: Int = 0,
    val added: Int = 0,
    val updated: Int = 0,
    val removed: Int = 0,
    val failed: Int = 0,
    val partialsRemoved: Int = 0,
    val trashPruned: Int = 0,
    val tookMillis: Long = 0,
)

/**
 * Library import/reconcile. Files under the app-managed `Musika/` root are the
 * source of truth; Room is rebuilt to match them. Runs on the IO dispatcher and
 * only ever touches files through [LibraryStorage], so a stray `..` or an
 * absolute path can never escape the root.
 */
class LibraryImporter(
    private val repository: LibraryRepository,
    private val storage: LibraryStorage,
    private val tagReader: TagReader,
    private val clock: () -> Long = System::currentTimeMillis,
) {

    private val mutex = Mutex()

    suspend fun reconcile(): ReconcileReport = mutex.withLock {
        withContext(Dispatchers.IO) { runReconcile() }
    }

    private suspend fun runReconcile(): ReconcileReport {
        val started = clock()
        storage.ensureRoot()
        val partials = storage.deletePartials()
        val trashed = storage.pruneTrash()

        val existingByPath = repository.tracksByPath()
        val scannedTracks = ArrayList<TrackEntity>()
        val presentPaths = LinkedHashSet<String>()
        val seenHashes = HashSet<String>()
        var added = 0
        var updated = 0
        var failed = 0

        for (file in storage.listAudioFiles()) {
            val relative = storage.relative(file) ?: continue
            presentPaths.add(relative)

            val existing = existingByPath[relative]
            val unchanged = existing != null &&
                existing.fileSize == file.length() &&
                existing.fileMtime == file.lastModified() &&
                existing.artPath?.let { File(it).isFile } != false

            if (unchanged && existing != null) {
                // Cheap path: no hashing and no tag read on every launch.
                if (seenHashes.add(existing.hash)) scannedTracks.add(existing)
                continue
            }

            try {
                val hash = storage.sha256(file)
                if (!seenHashes.add(hash)) {
                    // Byte-identical duplicate: keep one row, still count the
                    // file as present so reconcile does not delete the survivor.
                    continue
                }
                val tags = tagReader.read(file)
                val track = buildTrack(file, relative, hash, tags)
                scannedTracks.add(track)
                if (existing == null) added++ else updated++
            } catch (_: Exception) {
                failed++
            }
        }

        // Drop rows whose files vanished, then rebuild derived tables. A file
        // that was removed disappears from `presentPaths`, and `applyScan`
        // deletes only database rows — never anything outside the root.
        val removed = existingByPath.keys.count { it !in presentPaths }
        repository.applyScan(scannedTracks, presentPaths)

        return ReconcileReport(
            scanned = presentPaths.size,
            added = added,
            updated = updated,
            removed = removed,
            failed = failed,
            partialsRemoved = partials,
            trashPruned = trashed,
            tookMillis = clock() - started,
        )
    }

    private fun buildTrack(file: File, relative: String, hash: String, tags: TagData): TrackEntity {
        val fallbackTitle = fallbackTitle(file)
        val title = tags.title.ifBlank { fallbackTitle }
        val artist = tags.artist
        val album = tags.album.ifBlank { file.parentFile?.name.orEmpty() }
        return TrackEntity(
            hash = hash,
            title = title,
            artist = artist,
            album = album,
            albumArtist = tags.albumArtist.ifBlank { artist },
            trackNo = tags.trackNo,
            discNo = tags.discNo,
            year = tags.year,
            genre = tags.genre,
            duration = tags.durationMs / 1000.0,
            path = relative,
            artPath = tags.artPath,
            lyrics = tags.lyrics,
            titleSort = SortNames.key(title),
            fileSize = file.length(),
            fileMtime = file.lastModified(),
            importedAt = clock() / 1000.0,
        )
    }

    /** `01 - Song.mp3` / `01 Song.flac` -> `Song`. */
    private fun fallbackTitle(file: File): String {
        val withoutExtension = file.nameWithoutExtension
        val stripped = withoutExtension.replace(Regex("^\\s*\\d{1,3}\\s*[-._)]\\s*"), "")
        return stripped.ifBlank { withoutExtension }
    }

    companion object {
        const val DEFAULT_ROOT_DIR = "Musika"
    }
}
