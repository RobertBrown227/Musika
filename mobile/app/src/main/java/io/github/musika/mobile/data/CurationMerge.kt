package io.github.musika.mobile.data

/**
 * Last-write-wins helpers shared by the sync merge and the local curation
 * updates. Timestamps are Unix seconds (possibly fractional), matching the
 * desktop's `curation_updated_at` columns.
 *
 * Rules (see `docs/epics-1.6.md` C11):
 *  - ratings/favourites: the newer `curation_updated_at` wins; on a tie the
 *    caller keeps the desktop value.
 *  - play count: `max(local, remote)`.
 *  - last played: the newer timestamp.
 */
object CurationMerge {

    data class Winner<T>(val value: T, val updatedAt: Double, val fromRemote: Boolean)

    /**
     * @param localUpdatedAt local curation timestamp
     * @param remoteUpdatedAt remote curation timestamp
     * @param tieKeepsLocal true for the desktop tie-break (desktop is the
     *   remote side on the phone, so a tie keeps remote there; the phone keeps
     *   the incoming desktop value)
     */
    fun <T> lastWriteWins(
        localValue: T,
        localUpdatedAt: Double,
        remoteValue: T,
        remoteUpdatedAt: Double,
        tieKeepsLocal: Boolean = false,
    ): Winner<T> {
        val remoteWins = if (remoteUpdatedAt == localUpdatedAt) {
            !tieKeepsLocal
        } else {
            remoteUpdatedAt > localUpdatedAt
        }
        return if (remoteWins) {
            Winner(remoteValue, remoteUpdatedAt, fromRemote = true)
        } else {
            Winner(localValue, localUpdatedAt, fromRemote = false)
        }
    }

    fun mergePlayCount(local: Int, remote: Int): Int = maxOf(local, remote)

    fun mergeLastPlayed(local: Double, remote: Double): Double = maxOf(local, remote)

    /** Records that a local curation field changed now and needs reporting. */
    fun stamp(nowSeconds: Double = System.currentTimeMillis() / 1000.0): Double = nowSeconds
}
