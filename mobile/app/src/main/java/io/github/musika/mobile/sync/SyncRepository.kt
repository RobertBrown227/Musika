package io.github.musika.mobile.sync

import io.github.musika.mobile.data.ArtworkStore
import io.github.musika.mobile.data.CurationMerge
import io.github.musika.mobile.data.LibraryRepository
import io.github.musika.mobile.data.LibraryStorage
import io.github.musika.mobile.data.SyncStateEntity
import io.github.musika.mobile.data.TrackEntity
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import java.io.IOException

/** Progress emitted by [SyncRepository.run]; already marshalled off the UI. */
data class SyncProgress(
    val stage: String,
    val filesDone: Int = 0,
    val filesTotal: Int = 0,
    val bytes: Long = 0,
    val current: String = "",
)

data class SyncResult(
    val status: String,
    val added: Int = 0,
    val removed: Int = 0,
    val downloadedBytes: Long = 0,
    val error: String? = null,
    val finishedAt: Double = 0.0,
)

/**
 * The phone side of one sync: pull the manifest, download what is missing,
 * apply Room content, report state and curation, then mirror deletions.
 *
 * Runs entirely on [Dispatchers.IO]. Deletions happen only after a complete
 * manifest transfer; a cancelled or failed run keeps every verified file.
 */
class SyncRepository(
    private val repository: LibraryRepository,
    private val storage: LibraryStorage,
    private val secureStore: SecureStore,
    private val artworkStore: ArtworkStore,
    private val http: OkHttpClient = SyncApi.http,
) {

    private val downloader = Downloader(storage)
    private val apply = ApplyContent(repository, storage, artworkStore)

    suspend fun run(
        progress: (SyncProgress) -> Unit = {},
        isCancelled: () -> Boolean = { false },
    ): SyncResult = withContext(Dispatchers.IO) {
        val pairing = secureStore.load()
            ?: return@withContext SyncResult("failed", error = "Pair with the computer first")
        val client = connect(pairing)
        var bytes = 0L
        var added = 0
        try {
            progress(SyncProgress("manifest"))
            val manifest = client.manifest()
            val tracks = manifest.tracks
            val total = tracks.size
            val existing = repository.allTracks().associateBy { it.hash }

            val needed = tracks.mapNotNull { track ->
                val file = storage.resolve(track.path)
                val present = file?.isFile == true && file.length() == track.size
                track.size.takeIf { !present }
            }.sum()
            if (needed > 0 && !storage.hasRoomFor(needed)) {
                throw IOException(
                    "Not enough free space: need ${formatBytes(needed)}, " +
                        "have ${formatBytes(storage.freeSpaceBytes())}",
                )
            }

            val artwork = apply.ensureArtwork(client, tracks, manifest.artists)

            var done = 0
            val batch = ArrayList<TrackEntity>(BATCH)
            for (track in tracks) {
                if (isCancelled()) {
                    return@withContext SyncResult("cancelled", added = added, downloadedBytes = bytes)
                }
                val file = storage.resolve(track.path)
                val present = file?.isFile == true && file.length() == track.size
                if (!present) {
                    progress(SyncProgress("transfer", done, total, bytes, track.path))
                    val downloaded = downloader.download(
                        client = client,
                        sha256 = track.sha256,
                        relativePath = track.path,
                        expectedSize = track.size,
                        onBytes = { bytes += it },
                        isCancelled = isCancelled,
                    )
                    if (downloaded == null) {
                        if (isCancelled()) {
                            return@withContext SyncResult(
                                "cancelled", added = added, downloadedBytes = bytes,
                            )
                        }
                        throw IOException("Could not download ${track.path}")
                    }
                    added += 1
                }
                batch += ApplyContent.toEntity(track, existing[track.sha256], artwork)
                if (batch.size >= BATCH) {
                    repository.database.trackDao().upsertAll(batch.toList())
                    batch.clear()
                }
                done += 1
                progress(SyncProgress("transfer", done, total, bytes, track.path))
            }
            if (batch.isNotEmpty()) repository.database.trackDao().upsertAll(batch)

            progress(SyncProgress("library", total, total, bytes))
            repository.rebuildAggregates()
            repository.applyArtistArt(ApplyContent.artistArt(manifest.artists, artwork))
            apply.applyPlaylists(manifest)

            if (isCancelled()) {
                return@withContext SyncResult("cancelled", added = added, downloadedBytes = bytes)
            }

            progress(SyncProgress("cleanup", total, total, bytes))
            val removal = apply.removeStale(manifest)

            progress(SyncProgress("state", total, total, bytes))
            val installed = tracks.mapNotNull { track ->
                val file = storage.resolve(track.path) ?: return@mapNotNull null
                if (!file.isFile) return@mapNotNull null
                InstalledFile(track.sha256, file.length(), CurationMerge.stamp())
            }
            client.state(
                StateRequest(
                    deviceId = pairing.deviceId,
                    manifestGeneratedAt = manifest.generatedAt,
                    installed = installed,
                    storage = StorageInfo(
                        usedBytes = installed.sumOf { it.size },
                        freeBytes = storage.freeSpaceBytes(),
                        totalBytes = storage.root.totalSpace.takeIf { it > 0 },
                    ),
                ),
            )

            progress(SyncProgress("report", total, total, bytes))
            val report = reportCuration(client, pairing)
            val now = CurationMerge.stamp()
            val previous = repository.syncState()
            repository.saveSyncState(
                SyncStateEntity(
                    deviceId = pairing.deviceId,
                    serverUrl = pairing.serverUrl,
                    lastSyncAt = if (report.failed) {
                        previous?.lastSyncAt ?: 0.0
                    } else {
                        report.cutoff
                    },
                    lastManifestAt = now,
                    lastReportJson = report.summary,
                    schema = SyncSchema.NAME,
                    updatedAt = now,
                ),
            )
            progress(SyncProgress("done", total, total, bytes))
            SyncResult(
                status = "ok",
                added = added,
                removed = removal.removed,
                downloadedBytes = bytes,
                finishedAt = now,
            )
        } catch (e: Exception) {
            SyncResult(
                status = "failed",
                added = added,
                downloadedBytes = bytes,
                error = e.message ?: e::class.java.simpleName,
                finishedAt = CurationMerge.stamp(),
            )
        }
    }

    private data class ReportOutcome(
        val sent: Boolean,
        val failed: Boolean,
        val summary: String?,
        /** Phone-clock cutoff for the next report: only later edits are resent. */
        val cutoff: Double,
    )

    /**
     * Sends curation changed since the last successful report. Runs only after
     * a complete transfer; a failure leaves the pending rows pending.
     */
    private suspend fun reportCuration(
        client: SyncClient,
        pairing: SecureStore.Pairing,
    ): ReportOutcome {
        val state = repository.syncState()
        val since = state?.lastSyncAt ?: 0.0
        val entries = CurationReport.entries(repository.allTracks(), since)
        if (entries.isEmpty()) {
            return ReportOutcome(
                sent = false,
                failed = false,
                summary = null,
                cutoff = CurationMerge.stamp(),
            )
        }
        // Advance past exactly what was sent: a truncated batch is re-offered
        // next sync instead of being silently skipped.
        val cutoff = entries.maxOf { it.updatedAt }
        return try {
            val response = client.report(entries)
            ReportOutcome(
                sent = true,
                failed = false,
                summary = SyncApi.json.encodeToString(
                    ReportResponse.serializer(),
                    response,
                ),
                cutoff = cutoff,
            )
        } catch (e: Exception) {
            ReportOutcome(sent = false, failed = true, summary = null, cutoff = since)
        }
    }

    /**
     * The client for this run: the saved address, or the same port on loopback
     * when that address does not answer.
     *
     * The desktop keeps one port for both the LAN server and the `adb reverse`
     * tunnel, so a phone paired over Wi-Fi can keep syncing over the cable
     * without being re-paired or edited.
     */
    private fun connect(pairing: SecureStore.Pairing): SyncClient {
        val direct = SyncClient(pairing, http)
        try {
            direct.probe()
            return direct
        } catch (exc: IOException) {
            val loopback = SyncApi.loopbackUrl(pairing.serverUrl) ?: throw exc
            val tunnelled = SyncClient(pairing, http, loopback)
            try {
                tunnelled.probe()
            } catch (tunnel: IOException) {
                throw IOException(
                    "Could not reach the computer at ${pairing.serverUrl} or over USB " +
                        "($loopback). Check the cable, Wi-Fi, or that Musika is open.",
                    exc,
                )
            }
            return tunnelled
        }
    }

    private companion object {
        const val BATCH = 50
    }
}
fun formatBytes(bytes: Long): String {
    if (bytes < 1024) return "$bytes B"
    val units = listOf("KB", "MB", "GB", "TB")
    var value = bytes.toDouble()
    var unit = -1
    while (value >= 1024 && unit < units.lastIndex) {
        value /= 1024
        unit += 1
    }
    return "%.1f %s".format(value, units[unit])
}
