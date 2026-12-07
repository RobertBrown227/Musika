package io.github.musika.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class LibraryStorageTest {

    @get:Rule
    val temp = TemporaryFolder()

    private fun storage(): LibraryStorage = LibraryStorage(temp.newFolder("Musika"))

    @Test
    fun `install verifies sha256 and replaces atomically`() {
        val storage = storage()
        val relative = "Artist/Album/01 - Song.mp3"
        val target = storage.resolve(relative)!!
        target.parentFile!!.mkdirs()
        target.writeText("old copy")

        val part = File(target.parentFile, target.name + ".part")
        part.writeText("new audio bytes")
        val expected = storage.sha256(part)

        val installed = storage.installPart(part, relative, expected)

        assertNotNull(installed)
        assertEquals("new audio bytes", target.readText())
        assertFalse(part.exists())
    }

    @Test
    fun `checksum mismatch deletes the part and keeps the previous copy`() {
        val storage = storage()
        val relative = "Artist/Album/01 - Song.mp3"
        val target = storage.resolve(relative)!!
        target.parentFile!!.mkdirs()
        target.writeText("verified previous copy")

        val part = File(target.parentFile, target.name + ".part")
        part.writeText("corrupt bytes")

        val installed = storage.installPart(part, relative, "0".repeat(64))

        assertNull(installed)
        assertEquals("verified previous copy", target.readText())
        assertFalse(part.exists())
    }

    @Test
    fun `install refuses traversal and part files outside the root`() {
        val storage = storage()
        val outside = temp.newFile("outside.mp3")
        outside.writeText("x")

        assertNull(storage.installPart(outside, "../outside-installed.mp3", storage.sha256(outside)))
        assertFalse(File(temp.root, "outside-installed.mp3").exists())
    }

    @Test
    fun `delete is confined to the root`() {
        val storage = storage()
        val outside = temp.newFile("outside.txt")
        assertFalse(storage.delete("../outside.txt"))
        assertTrue(outside.exists())

        val inside = temp.newFile("Musika/inside.txt")
        assertTrue(storage.delete("inside.txt"))
        assertFalse(inside.exists())
    }

    @Test
    fun `trash retains then prunes`() {
        val storage = storage()
        storage.ensureRoot()
        val file = temp.newFile("Musika/old.mp3")
        file.writeText("audio")

        assertTrue(storage.moveToTrash("old.mp3", nowMillis = 1_000_000L))
        assertFalse(file.exists())
        val trashed = storage.trashDir.listFiles()!!
        assertEquals(1, trashed.size)
        trashed.first().setLastModified(1_000L)

        val removed = storage.pruneTrash(maxAgeMillis = 0, nowMillis = 2_000_000L)
        assertEquals(1, removed)
        assertEquals(0, storage.trashDir.listFiles()!!.size)
    }

    @Test
    fun `lists only audio files under the root`() {
        val storage = storage()
        storage.ensureRoot()
        File(storage.root, "Artist").mkdirs()
        temp.newFile("Musika/a.mp3").writeText("a")
        temp.newFile("Musika/Artist/b.FLAC").writeText("b")
        temp.newFile("Musika/Artist/c.part").writeText("c")
        temp.newFile("Musika/notes.txt").writeText("notes")
        storage.trashDir.mkdirs()
        temp.newFile("Musika/.trash/d.mp3").writeText("d")

        val names = storage.listAudioFiles().map { it.name }

        assertEquals(listOf("a.mp3", "b.FLAC"), names)
    }

    @Test
    fun `free space is reported for an existing root`() {
        val storage = storage()
        assertTrue(storage.freeSpaceBytes() > 0)
    }

    @Test
    fun `partial cleanup removes stale parts`() {
        val storage = storage()
        storage.ensureRoot()
        temp.newFile("Musika/x.mp3.part").writeText("partial")
        val complete = temp.newFile("Musika/x.mp3")
        complete.writeText("done")

        assertEquals(1, storage.deletePartials())
        assertTrue(complete.exists())
    }
}
