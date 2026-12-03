package io.github.musika.mobile.data

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class LibraryDaoTest {

    private lateinit var db: MusikaDatabase
    private lateinit var repository: LibraryRepository

    @Before
    fun setUp() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        db = Room.inMemoryDatabaseBuilder(context, MusikaDatabase::class.java).build()
        repository = LibraryRepository(db)
    }

    @After
    fun tearDown() {
        db.close()
    }

    private fun track(hash: String, title: String, artist: String = "Artist", album: String = "Album") = TrackEntity(
        hash = hash,
        title = title,
        artist = artist,
        album = album,
        albumArtist = artist,
        trackNo = hash.takeLast(1).toIntOrNull() ?: 0,
        path = "$artist/$album/$title.mp3",
        titleSort = SortNames.key(title),
        fileSize = 10,
        fileMtime = 20,
    )

    @Test
    fun insertsAndPagesTracks() = runBlocking {
        db.trackDao().upsertAll(listOf(track("h1", "Beta"), track("h2", "Alpha")))

        val page = repository.pagedTracks().load(
            androidx.paging.PagingSource.LoadParams.Refresh(key = 0, loadSize = 10, placeholdersEnabled = false),
        ) as androidx.paging.PagingSource.LoadResult.Page

        assertEquals(listOf("Alpha", "Beta"), page.data.map { it.title })
    }

    @Test
    fun ratingAndFavouriteStampCurationTime() = runBlocking {
        db.trackDao().upsert(track("h1", "Song"))

        repository.setRating("h1", 4, now = 123.0)
        repository.setFavorite("h1", true, now = 124.0)

        val row = db.trackDao().byHash("h1")!!
        assertEquals(4, row.rating)
        assertTrue(row.favorite)
        assertEquals(124.0, row.curationUpdatedAt, 0.0)
    }

    @Test
    fun playCountIncrements() = runBlocking {
        db.trackDao().upsert(track("h1", "Song"))
        repository.recordPlay("h1", playedAt = 42.0)
        repository.recordPlay("h1", playedAt = 50.0)

        val row = db.trackDao().byHash("h1")!!
        assertEquals(2, row.playCount)
        assertEquals(50.0, row.lastPlayed, 0.0)
    }

    @Test
    fun applyScanDropsVanishedRowsAndRebuildsAggregates() = runBlocking {
        db.trackDao().upsertAll(listOf(track("h1", "Keep"), track("h2", "Drop")))
        repository.rebuildAggregates()
        assertEquals(1, db.albumDao().count())

        val keep = track("h1", "Keep")
        repository.applyScan(listOf(keep), presentPaths = listOf(keep.path))

        assertNotNull(db.trackDao().byHash("h1"))
        assertNull(db.trackDao().byHash("h2"))
        assertEquals(1, db.artistDao().count())
        assertEquals("Artist", db.albumDao().all().single().albumArtist)
    }

    @Test
    fun playlistTracksKeepOrderAndCascade() = runBlocking {
        db.trackDao().upsertAll(listOf(track("h1", "One"), track("h2", "Two"), track("h3", "Three")))
        val id = repository.createPlaylist("Evening")
        repository.replacePlaylistTracks(id, listOf("h3", "h1", "h2"))

        assertEquals(listOf("Three", "One", "Two"), repository.playlistTracks(id).map { it.title })

        repository.deletePlaylist(id)
        assertNull(db.playlistDao().byId(id))
        assertEquals(0, db.playlistDao().trackCount(id))
    }

    @Test
    fun searchCoversSongsAlbumsArtistsAndPlaylists() = runBlocking {
        db.trackDao().upsertAll(listOf(track("h1", "Night Train", artist = "Night Artist", album = "Night Album")))
        repository.rebuildAggregates()
        repository.createPlaylist("Night Mix")

        val results = repository.search("Night").load(
            androidx.paging.PagingSource.LoadParams.Refresh(key = 0, loadSize = 50, placeholdersEnabled = false),
        ) as androidx.paging.PagingSource.LoadResult.Page

        val kinds = results.data.map { it.kind }.toSet()
        assertTrue(kinds.contains(SearchHit.KIND_TRACK))
        assertTrue(kinds.contains(SearchHit.KIND_ALBUM))
        assertTrue(kinds.contains(SearchHit.KIND_ARTIST))
        assertTrue(kinds.contains(SearchHit.KIND_PLAYLIST))
    }

    @Test
    fun syncStateIsSingleRow() = runBlocking {
        repository.saveSyncState(SyncStateEntity(deviceId = "a", lastSyncAt = 1.0))
        repository.saveSyncState(SyncStateEntity(deviceId = "b", lastSyncAt = 2.0))

        val state = repository.syncState()!!
        assertEquals("b", state.deviceId)
        assertEquals(2.0, state.lastSyncAt, 0.0)
    }
}
