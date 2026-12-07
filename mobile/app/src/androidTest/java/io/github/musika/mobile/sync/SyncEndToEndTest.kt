package io.github.musika.mobile.sync

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import io.github.musika.mobile.MusikaApp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * End-to-end against the real desktop server on the host.
 *
 * Started by `tools/sync-fixture-server.py`; run with:
 *
 *     adb shell am instrument -w \
 *       -e serverUrl http://10.0.2.2:PORT -e code ABCD-EFGH \
 *       -e class io.github.musika.mobile.sync.SyncEndToEndTest \
 *       io.github.musika.mobile.debug.test/androidx.test.runner.AndroidJUnitRunner
 *
 * It pairs, downloads the fixture library, verifies every file, rates a song
 * locally and syncs again so the report reaches the desktop.
 */
@RunWith(AndroidJUnit4::class)
class SyncEndToEndTest {

    @Test
    fun pairsDownloadsCuratesAndReportsBack() = runBlocking {
        val args = InstrumentationRegistry.getArguments()
        val url = args.getString("serverUrl")
        val code = args.getString("code")
        assumeTrue("Needs -e serverUrl and -e code", url != null && code != null)

        val context = ApplicationProvider.getApplicationContext<Context>()
        val container = (context as MusikaApp).container
        // The sync is incremental, so a previous run's library would make a
        // second run download nothing. Start from a clean install each time.
        container.database.clearAllTables()
        container.storage.root.listFiles()?.forEach { it.deleteRecursively() }
        container.storage.ensureRoot()
        container.secureStore.clear()

        val paired = withContext(Dispatchers.IO) {
            SyncApi.ping(url!!)
            SyncApi.pair(
                serverUrl = url,
                code = code!!,
                deviceName = "Emulator",
                deviceModel = "sdk_gphone64_x86_64",
                androidVersion = "15",
                appVersion = "1.6",
            )
        }
        container.secureStore.save(paired)
        assertEquals("dev_", paired.deviceId.take(4))

        val first = container.syncRepository.run()
        assertEquals("first sync: ${first.error}", "ok", first.status)
        assertTrue("downloaded tracks", first.added >= 3)

        val tracks = container.repository.allTracks()
        assertTrue("manual tracks after sync: ${tracks.size}", tracks.size >= 3)
        tracks.forEach { track ->
            val file = container.storage.resolve(track.path)
            assertNotNull("missing file for ${track.path}", file)
            assertTrue("not a file: ${track.path}", file!!.isFile)
        }

        // Curate on the phone, then sync again: the report goes to the desktop.
        val rated = tracks.first()
        container.repository.setRating(rated.hash, 5)
        container.repository.setFavorite(rated.hash, true)
        val second = container.syncRepository.run()
        assertEquals("second sync: ${second.error}", "ok", second.status)

        val summary = container.repository.syncState()?.lastReportJson ?: ""
        val applied = SyncApi.json
            .parseToJsonElement(summary)
            .jsonObject["applied"]!!
            .jsonPrimitive
            .int
        assertTrue("report response: $summary", applied >= 1)

        val curated = container.repository.track(rated.hash)
        assertEquals(5, curated?.rating)
        assertEquals(true, curated?.favorite)
    }
}
