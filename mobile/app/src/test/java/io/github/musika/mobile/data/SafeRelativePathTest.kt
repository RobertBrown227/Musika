package io.github.musika.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class SafeRelativePathTest {

    @get:Rule
    val temp = TemporaryFolder()

    @Test
    fun `accepts normal relative paths`() {
        assertEquals("Artist/2020 - Album/01 - Song.mp3", SafeRelativePath.sanitise("Artist/2020 - Album/01 - Song.mp3"))
        assertEquals("a/b", SafeRelativePath.sanitise("a//./b"))
        assertEquals("a/b", SafeRelativePath.sanitise("a\\b"))
    }

    @Test
    fun `rejects traversal absolute drives and empty values`() {
        listOf(
            null,
            "",
            "   ",
            "..",
            "../outside.mp3",
            "a/../../b",
            "/etc/passwd",
            "C:\\temp\\x.mp3",
            "a\u0000b",
            ".",
        ).forEach { assertNull("should reject: $it", SafeRelativePath.sanitise(it)) }
    }

    @Test
    fun `resolve stays under the root`() {
        val root = temp.newFolder("Musika")
        val resolved = SafeRelativePath.resolve(root, "Artist/song.mp3")
        assertTrue(resolved!!.path.startsWith(root.canonicalPath))
        assertNull(SafeRelativePath.resolve(root, "../escape.mp3"))
        assertNull(SafeRelativePath.resolve(root, "/tmp/escape.mp3"))
    }

    @Test
    fun `relativeTo only returns paths inside the root`() {
        val root = temp.newFolder("Musika")
        File(root, "Artist").mkdirs()
        val inside = temp.newFile("Musika/Artist/song.mp3")
        assertEquals("Artist/song.mp3", SafeRelativePath.relativeTo(root, inside))
        assertNull(SafeRelativePath.relativeTo(root, temp.newFile("elsewhere.mp3")))
    }

    @Test
    fun `sort names drop leading articles`() {
        assertEquals("beatles", SortNames.key("The Beatles"))
        assertEquals("album", SortNames.key("An Album"))
        assertEquals("song", SortNames.key("A Song"))
    }

    @Test
    fun `part suffix does not leak outside root`() {
        val root = temp.newFolder("Musika")
        val storage = LibraryStorage(root)
        assertFalse(storage.delete("../outside.txt"))
    }
}
