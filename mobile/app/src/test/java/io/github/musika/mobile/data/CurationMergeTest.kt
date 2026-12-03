package io.github.musika.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CurationMergeTest {

    @Test
    fun `newer remote curation wins`() {
        val winner = CurationMerge.lastWriteWins(localValue = 2, localUpdatedAt = 100.0, remoteValue = 4, remoteUpdatedAt = 200.0)
        assertEquals(4, winner.value)
        assertEquals(200.0, winner.updatedAt, 0.0)
        assertTrue(winner.fromRemote)
    }

    @Test
    fun `newer local curation wins`() {
        val winner = CurationMerge.lastWriteWins(localValue = 5, localUpdatedAt = 300.0, remoteValue = 1, remoteUpdatedAt = 200.0)
        assertEquals(5, winner.value)
        assertFalse(winner.fromRemote)
    }

    @Test
    fun `ties keep desktop (remote) by default`() {
        val winner = CurationMerge.lastWriteWins(localValue = 3, localUpdatedAt = 100.0, remoteValue = 4, remoteUpdatedAt = 100.0)
        assertEquals(4, winner.value)
        assertTrue(winner.fromRemote)
    }

    @Test
    fun `tie can be asked to keep local explicitly`() {
        val winner = CurationMerge.lastWriteWins(
            localValue = 3,
            localUpdatedAt = 100.0,
            remoteValue = 4,
            remoteUpdatedAt = 100.0,
            tieKeepsLocal = true,
        )
        assertEquals(3, winner.value)
        assertFalse(winner.fromRemote)
    }

    @Test
    fun `play counts merge by maximum`() {
        assertEquals(9, CurationMerge.mergePlayCount(9, 4))
        assertEquals(12, CurationMerge.mergePlayCount(3, 12))
        assertEquals(0, CurationMerge.mergePlayCount(0, 0))
    }

    @Test
    fun `last played takes the newer timestamp`() {
        assertEquals(500.0, CurationMerge.mergeLastPlayed(500.0, 100.0), 0.0)
        assertEquals(900.0, CurationMerge.mergeLastPlayed(100.0, 900.0), 0.0)
    }

    @Test
    fun `stamp is seconds not millis`() {
        val stamp = CurationMerge.stamp()
        // Now is far above 1e9 seconds but far below 1e9 milliseconds.
        assertTrue(stamp < 10_000_000_000.0)
        assertTrue(stamp > 1_000_000_000.0)
    }
}
