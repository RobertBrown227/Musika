package io.github.musika.mobile.ui.nowplaying

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class LyricsParserTest {

    @Test
    fun `synced lines are sorted by timestamp`() {
        val lines = parseLyrics(
            "[00:12.50]Second line\n[00:01.00]First line\n[00:30]Third line\n",
        )
        assertEquals(
            listOf("First line", "Second line", "Third line"),
            lines.map { it.second },
        )
        assertEquals(listOf(1_000L, 12_500L, 30_000L), lines.map { it.first })
    }

    @Test
    fun `plain lyrics keep their order with the last timestamp`() {
        val lines = parseLyrics("[00:05.00]Timed\nUntimed follow-up\nAnother")
        assertEquals(3, lines.size)
        assertEquals("Timed", lines[0].second)
        assertTrue(lines[1].first >= lines[0].first)
        assertTrue(lines[2].first >= lines[1].first)
    }

    @Test
    fun `blank and tag-only lines are dropped`() {
        val lines = parseLyrics("[00:01.00]\n\n[00:02.00]Word\n   \n")
        assertEquals(listOf("Word"), lines.map { it.second })
    }

    @Test
    fun `multiple timestamps on one line produce multiple entries`() {
        val lines = parseLyrics("[00:01.00][00:10.00]Chorus")
        assertEquals(listOf(1_000L, 10_000L), lines.map { it.first })
        assertEquals(listOf("Chorus", "Chorus"), lines.map { it.second })
    }

    @Test
    fun `empty text is empty`() {
        assertTrue(parseLyrics("").isEmpty())
    }
}
