package io.github.musika.mobile.sync

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import io.github.musika.mobile.MusikaApp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * The saved address is unreachable, so the sync must go over the cable.
 *
 * Run with the desktop's tunnel already up (fixture server `--usb`):
 *
 *     adb shell am instrument -w \
 *       -e serverUrl http://127.0.0.1:PORT -e code ABCD-EFGH \
 *       -e class io.github.musika.mobile.sync.UsbFallbackTest \
 *       io.github.musika.mobile.debug.test/androidx.test.runner.AndroidJUnitRunner
 *
 * It pairs over the tunnel, then rewrites the saved address to TEST-NET-1
 * (`192.0.2.1`, which never answers) and syncs again. A pass proves
 * `SyncRepository.connect` retried `127.0.0.1:PORT` — the Wi-Fi pairing path —
 * and that the same pairing secret still validates over the cable.
 */
@RunWith(AndroidJUnit4::class)
class UsbFallbackTest {

    @Test
    fun syncsOverLoopbackWhenTheSavedAddressFails() = runBlocking {
        val args = InstrumentationRegistry.getArguments()
        val url = args.getString("serverUrl")
        val code = args.getString("code")
        assumeTrue("Needs -e serverUrl and -e code", url != null && code != null)
        val tunnelUrl = url!!
        val pairCode = code!!

        val context = ApplicationProvider.getApplicationContext<Context>()
        val container = (context as MusikaApp).container
        container.database.clearAllTables()
        container.storage.root.listFiles()?.forEach { it.deleteRecursively() }
        container.storage.ensureRoot()
        container.secureStore.clear()

        val paired = withContext(Dispatchers.IO) {
            SyncApi.ping(tunnelUrl)
            SyncApi.pair(
                serverUrl = tunnelUrl,
                code = pairCode,
                deviceName = "Pixel",
                deviceModel = "comet",
                androidVersion = "16",
                appVersion = "1.6",
            )
        }
        assertTrue("tunnel URL: $tunnelUrl", tunnelUrl.contains("127.0.0.1"))
        val port = tunnelUrl.toHttpUrlOrNull()!!.port
        container.secureStore.save(paired.copy(serverUrl = lostLanUrl(port)))

        val result = container.syncRepository.run()
        assertEquals("sync over the cable: ${result.error}", "ok", result.status)
        assertTrue("downloaded tracks over the cable", result.added >= 3)

        // The pairing itself is untouched; only the address was stale.
        assertEquals(paired.deviceId, container.secureStore.load()?.deviceId)
    }

    /** TEST-NET-1 on the tunnel's port: the direct attempt always fails. */
    private fun lostLanUrl(port: Int) = "http://192.0.2.1:$port"
}
