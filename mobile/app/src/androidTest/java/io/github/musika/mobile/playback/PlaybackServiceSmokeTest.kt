package io.github.musika.mobile.playback

import android.content.ComponentName
import android.content.Context
import android.net.Uri
import android.os.SystemClock
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.TimeUnit
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Smoke test: the service can be bound through a MediaController and will
 * prepare a local file. It does not assert audible output and does not need a
 * fixture checked into the repo — a silent WAV is generated in the cache.
 *
 * MediaController requires every call on its application looper (the main
 * thread), so reads and writes go through [onMain].
 */
@RunWith(AndroidJUnit4::class)
class PlaybackServiceSmokeTest {

    private val instrumentation = InstrumentationRegistry.getInstrumentation()

    private fun <T> onMain(block: () -> T): T {
        var result: T? = null
        instrumentation.runOnMainSync { result = block() }
        @Suppress("UNCHECKED_CAST")
        return result as T
    }

    @Test
    fun servicePublishesSessionAndPreparesLocalFixture() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val fixture = writeSilentWav(context)

        val token = SessionToken(context, ComponentName(context, PlaybackService::class.java))
        val controller = MediaController.Builder(context, token)
            .buildAsync()
            .get(15, TimeUnit.SECONDS)

        try {
            assertTrue("MediaController should be connected", onMain { controller.isConnected })

            val item = MediaItem.Builder()
                .setMediaId("fixture")
                .setUri(Uri.fromFile(fixture))
                .setMediaMetadata(
                    MediaMetadata.Builder()
                        .setTitle("Fixture")
                        .setArtist("Musika test")
                        .build(),
                )
                .build()
            onMain {
                controller.setMediaItem(item)
                controller.prepare()
            }

            val ready = waitUntil(READY_TIMEOUT_MS) {
                onMain { controller.playbackState == Player.STATE_READY }
            }
            assertTrue("fixture should reach STATE_READY", ready)
            assertEquals(1, onMain { controller.mediaItemCount })
            assertNotNull(onMain { controller.currentMediaItem })

            onMain { controller.play() }
            val playing = waitUntil(READY_TIMEOUT_MS) { onMain { controller.isPlaying } }
            assertTrue("fixture should start playing", playing)
            onMain { controller.pause() }
        } finally {
            onMain { controller.release() }
        }
    }

    private fun waitUntil(timeoutMs: Long, condition: () -> Boolean): Boolean {
        val deadline = SystemClock.uptimeMillis() + timeoutMs
        while (SystemClock.uptimeMillis() < deadline) {
            if (condition()) return true
            Thread.sleep(50)
        }
        return condition()
    }

    /** 0.5 s of 8 kHz mono 16-bit silence, written without an asset. */
    private fun writeSilentWav(context: Context): File {
        val sampleRate = 8_000
        val sampleCount = sampleRate / 2
        val dataSize = sampleCount * 2
        val buffer = ByteBuffer.allocate(HEADER_BYTES + dataSize).order(ByteOrder.LITTLE_ENDIAN)
        buffer.put("RIFF".toByteArray(Charsets.US_ASCII))
        buffer.putInt(36 + dataSize)
        buffer.put("WAVE".toByteArray(Charsets.US_ASCII))
        buffer.put("fmt ".toByteArray(Charsets.US_ASCII))
        buffer.putInt(16) // PCM fmt chunk size
        buffer.putShort(1) // PCM
        buffer.putShort(1) // mono
        buffer.putInt(sampleRate)
        buffer.putInt(sampleRate * 2) // byte rate
        buffer.putShort(2) // block align
        buffer.putShort(16) // bits per sample
        buffer.put("data".toByteArray(Charsets.US_ASCII))
        buffer.putInt(dataSize)
        repeat(sampleCount) { buffer.putShort(0) }

        return File(context.cacheDir, "playback-fixture.wav").apply {
            writeBytes(buffer.array())
        }
    }

    private companion object {
        const val HEADER_BYTES = 44
        const val READY_TIMEOUT_MS = 10_000L
    }
}
