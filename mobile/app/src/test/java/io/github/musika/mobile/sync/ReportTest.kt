package io.github.musika.mobile.sync

import io.github.musika.mobile.data.TrackEntity
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ReportTest {

    private fun track(
        hash: String,
        updated: Double,
        rating: Int = 0,
        playCount: Int = 0,
        lastPlayed: Double = 0.0,
        favorite: Boolean = false,
    ) = TrackEntity(
        hash = hash,
        title = hash,
        curationUpdatedAt = updated,
        rating = rating,
        playCount = playCount,
        lastPlayed = lastPlayed,
        favorite = favorite,
    )

    @Test
    fun `only rows newer than the last successful report are sent`() {
        val entries = CurationReport.entries(
            listOf(track("a", 5.0), track("b", 10.0), track("c", 7.0)),
            since = 7.0,
        )
        assertEquals(listOf("b"), entries.map { it.sha256 })
    }

    @Test
    fun `values and timestamps map onto the wire entry`() {
        val entry = CurationReport.entries(
            listOf(track("a", 9.5, rating = 4, playCount = 12, lastPlayed = 1760001234.5, favorite = true)),
            since = 0.0,
        ).single()
        assertEquals("a", entry.sha256)
        assertEquals(4, entry.rating)
        assertEquals(12, entry.playCount)
        assertEquals(1760001234.5, entry.lastPlayed!!, 0.0001)
        assertEquals(true, entry.favorite)
        assertEquals(9.5, entry.updatedAt, 0.0001)
    }

    @Test
    fun `never played becomes a null timestamp rather than zero`() {
        val entry = CurationReport.entries(listOf(track("a", 1.0)), since = 0.0).single()
        assertNull(entry.lastPlayed)
    }

    @Test
    fun `the batch is capped at the server limit`() {
        val tracks = (1..5).map { track("t$it", it.toDouble()) }
        assertEquals(2, CurationReport.entries(tracks, since = 0.0, limit = 2).size)
    }

    @Test
    fun `nothing pending means an empty batch`() {
        assertEquals(emptyList<ReportEntry>(), CurationReport.entries(listOf(track("a", 1.0)), since = 1.0))
    }
}
