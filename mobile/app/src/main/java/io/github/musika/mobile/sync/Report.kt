package io.github.musika.mobile.sync

import io.github.musika.mobile.data.TrackEntity

/**
 * Builds the curation batch sent on `POST /v1/report`.
 *
 * Only rows changed since the last successful report are sent; each entry
 * carries the absolute phone values plus the timestamp the desktop merges
 * with (last-write-wins for rating/favourite, max for play count).
 */
object CurationReport {

    const val MAX_ENTRIES = 5_000

    fun entries(
        tracks: List<TrackEntity>,
        since: Double,
        limit: Int = MAX_ENTRIES,
    ): List<ReportEntry> = tracks.asSequence()
        .filter { it.curationUpdatedAt > since }
        .take(limit)
        .map { track ->
            ReportEntry(
                sha256 = track.hash,
                playCount = track.playCount,
                lastPlayed = track.lastPlayed.takeIf { it > 0.0 },
                rating = track.rating,
                favorite = track.favorite,
                updatedAt = track.curationUpdatedAt,
            )
        }
        .toList()
}
