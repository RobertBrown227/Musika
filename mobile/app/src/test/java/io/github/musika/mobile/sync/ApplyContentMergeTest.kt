package io.github.musika.mobile.sync

import io.github.musika.mobile.data.TrackEntity
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ApplyContentMergeTest {

    private fun manifest(
        rating: Int = 4,
        favorite: Boolean = true,
        curation: Double = 100.0,
    ) = ManifestTrack(
        id = 7,
        sha256 = "a".repeat(64),
        path = "Aurora Fields/Low Tide/01 - Harbour Lights.mp3",
        title = "Harbour Lights",
        artist = "Aurora Fields",
        album = "Low Tide",
        rating = rating,
        favorite = favorite,
        curationUpdatedAt = curation,
    )

    private fun local(rating: Int, favorite: Boolean, curation: Double) = TrackEntity(
        hash = "a".repeat(64),
        title = "Harbour Lights",
        path = "Aurora Fields/Low Tide/01 - Harbour Lights.mp3",
        rating = rating,
        favorite = favorite,
        curationUpdatedAt = curation,
    )

    @Test
    fun `a newer desktop stamp wins over the local edit`() {
        val merged = ApplyContent.toEntity(manifest(rating = 4, curation = 200.0), local(5, false, 150.0), emptyMap())
        assertEquals(4, merged.rating)
        assertTrue(merged.favorite)
        assertEquals(200.0, merged.curationUpdatedAt, 0.0001)
    }

    @Test
    fun `a local edit since the manifest survives the apply`() {
        val merged = ApplyContent.toEntity(manifest(rating = 4, curation = 100.0), local(5, true, 150.0), emptyMap())
        assertEquals(5, merged.rating)
        assertTrue(merged.favorite)
        assertEquals(150.0, merged.curationUpdatedAt, 0.0001)
        // The phone value is still newer, so the report will pick it up.
        assertTrue(merged.curationUpdatedAt > 100.0)
    }

    @Test
    fun `an equal stamp resolves to the desktop value`() {
        val merged = ApplyContent.toEntity(manifest(rating = 0, curation = 150.0), local(3, false, 150.0), emptyMap())
        assertEquals(0, merged.rating)
        assertTrue(merged.favorite)
        assertEquals(150.0, merged.curationUpdatedAt, 0.0001)
    }

    @Test
    fun `a brand new track takes the manifest curation`() {
        val merged = ApplyContent.toEntity(manifest(rating = 2, curation = 42.0), null, emptyMap())
        assertEquals(2, merged.rating)
        assertTrue(merged.favorite)
        assertEquals(42.0, merged.curationUpdatedAt, 0.0001)
        assertEquals(0, merged.playCount)
    }

    @Test
    fun `artist portraits map by name and skip the ones that failed`() {
        val artists = listOf(
            ManifestArtist(name = "Aurora Fields", artSha256 = "sha-a"),
            ManifestArtist(name = "Nadia Okonkwo", artSha256 = "sha-b"),
            ManifestArtist(name = "No Portrait", artSha256 = null),
        )
        val artwork = mapOf("sha-a" to "/cache/art/a.jpg", "sha-b" to null)

        assertEquals(
            mapOf("Aurora Fields" to "/cache/art/a.jpg"),
            ApplyContent.artistArt(artists, artwork),
        )
    }
}
