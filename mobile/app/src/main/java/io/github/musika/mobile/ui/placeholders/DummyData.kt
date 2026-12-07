package io.github.musika.mobile.ui.placeholders

/**
 * In-memory fixtures for the T3.2 shell.
 *
 * Deliberately fictional: no network, no database, no artwork files. T3.3
 * replaces these with Room queries and T3.5 with real paged data; the shapes are
 * intentionally close to the planned entities so the swap is mechanical.
 */
data class DummyAlbum(
    val id: Int,
    val title: String,
    val artist: String,
    val year: Int,
    val trackCount: Int,
    val seed: Int,
)

data class DummyTrack(
    val id: Int,
    val title: String,
    val artist: String,
    val album: String,
    val durationSeconds: Int,
    val seed: Int,
) {
    val durationLabel: String
        get() = "%d:%02d".format(durationSeconds / 60, durationSeconds % 60)
}

data class DummyPlaylist(
    val id: Int,
    val name: String,
    val trackCount: Int,
    val seeds: List<Int>,
    val smart: Boolean = false,
    val updated: String = "Synced today",
)

data class DummyArtist(
    val id: Int,
    val name: String,
    val albumCount: Int,
    val songCount: Int,
    val seed: Int,
)

data class DummyDevice(
    val name: String,
    val connected: Boolean,
    val usedBytes: Long,
    val totalBytes: Long,
    val lastSync: String,
    val syncedSongs: Int,
    val syncedPlaylists: Int,
)

object DummyLibrary {
    val albums = listOf(
        DummyAlbum(1, "Paper Boats", "Harbour Lights", 2024, 11, 0),
        DummyAlbum(2, "Low Tide", "Mara Vell", 2023, 9, 1),
        DummyAlbum(3, "Salt & Signal", "The Quiet Hours", 2025, 12, 2),
        DummyAlbum(4, "Glasshouse", "Iris Bloom", 2022, 8, 3),
        DummyAlbum(5, "The Long Way Round", "Northbound", 2024, 14, 4),
        DummyAlbum(6, "Field Notes", "Sable Choir", 2021, 10, 5),
        DummyAlbum(7, "Night Ferry", "Owen Rook", 2025, 7, 6),
        DummyAlbum(8, "Blue Hour", "Lumen", 2023, 9, 7),
        DummyAlbum(9, "Harbour Sessions", "Harbour Lights", 2022, 6, 1),
        DummyAlbum(10, "Tidal", "Mara Vell", 2020, 11, 5),
    )

    val tracks = listOf(
        DummyTrack(1, "Paper Boats", "Harbour Lights", "Paper Boats", 238, 0),
        DummyTrack(2, "Low Tide", "Mara Vell", "Low Tide", 194, 1),
        DummyTrack(3, "Salt & Signal", "The Quiet Hours", "Salt & Signal", 267, 2),
        DummyTrack(4, "Glasshouse", "Iris Bloom", "Glasshouse", 221, 3),
        DummyTrack(5, "The Long Way Round", "Northbound", "The Long Way Round", 312, 4),
        DummyTrack(6, "Field Notes", "Sable Choir", "Field Notes", 176, 5),
        DummyTrack(7, "Night Ferry", "Owen Rook", "Night Ferry", 254, 6),
        DummyTrack(8, "Blue Hour", "Lumen", "Blue Hour", 203, 7),
        DummyTrack(9, "Harbour Lights", "Harbour Lights", "Harbour Sessions", 188, 1),
        DummyTrack(10, "Paper Boats (Reprise)", "Harbour Lights", "Paper Boats", 96, 2),
        DummyTrack(11, "Tidal", "Mara Vell", "Tidal", 241, 5),
        DummyTrack(12, "Slow Water", "The Quiet Hours", "Salt & Signal", 229, 7),
        DummyTrack(13, "Lighthouse", "Northbound", "The Long Way Round", 285, 3),
        DummyTrack(14, "Evening Ferry", "Owen Rook", "Night Ferry", 207, 4),
    )

    val artists = listOf(
        DummyArtist(1, "Harbour Lights", 2, 17, 0),
        DummyArtist(2, "Mara Vell", 2, 20, 1),
        DummyArtist(3, "The Quiet Hours", 1, 12, 2),
        DummyArtist(4, "Iris Bloom", 1, 8, 3),
        DummyArtist(5, "Northbound", 1, 14, 4),
        DummyArtist(6, "Sable Choir", 1, 10, 5),
        DummyArtist(7, "Owen Rook", 1, 7, 6),
        DummyArtist(8, "Lumen", 1, 9, 7),
        DummyArtist(9, "Coastal Chorus", 1, 6, 2),
    )

    val playlists = listOf(
        DummyPlaylist(1, "Evening", 24, listOf(0, 1, 5, 6)),
        DummyPlaylist(2, "Sunday drive", 41, listOf(4, 2, 7, 3)),
        DummyPlaylist(3, "Deep focus", 33, listOf(5, 6, 1, 2), smart = true),
        DummyPlaylist(4, "Harbour walk", 18, listOf(0, 8, 3, 4)),
        DummyPlaylist(5, "Late night", 27, listOf(6, 7, 1, 5)),
        DummyPlaylist(6, "Kitchen radio", 52, listOf(2, 4, 0, 7)),
    )

    val nowPlaying = tracks.first()

    val device = DummyDevice(
        name = "Rob's Pixel 8",
        connected = true,
        usedBytes = 12_600_000_000L,
        totalBytes = 128_000_000_000L,
        lastSync = "2 minutes ago",
        syncedSongs = 1_248,
        syncedPlaylists = 34,
    )

    val genres = listOf(
        "Ambient" to 5,
        "Electronic" to 3,
        "Folk" to 0,
        "Jazz" to 6,
        "Classical" to 7,
        "Soul" to 1,
        "Rock" to 4,
        "Soundtrack" to 2,
    )

    val recentSearches = listOf("Harbour Lights", "Low Tide", "Night Ferry", "Blue Hour")
}

internal fun Long.toGigabytes(): String {
    val gb = this / 1_000_000_000.0
    return if (gb >= 10) "%.1f GB".format(gb) else "%.2f GB".format(gb)
}
