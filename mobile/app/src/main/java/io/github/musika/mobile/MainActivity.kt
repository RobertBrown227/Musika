package io.github.musika.mobile

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import io.github.musika.mobile.playback.PlaybackController
import io.github.musika.mobile.ui.components.toPlaybackTrack
import io.github.musika.mobile.ui.navigation.MusikaAppShell
import io.github.musika.mobile.ui.theme.MusikaTheme

/**
 * Single activity for Musika Mobile. The whole UI is Compose; the shell owns
 * navigation, bottom bar and the mini player slot.
 */
class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val container = (application as MusikaApp).container
        setContent {
            MusikaTheme {
                val scope = rememberCoroutineScope()
                val playback = remember { PlaybackController(applicationContext, scope) }
                val playbackState by playback.state.collectAsState()

                LaunchedEffect(Unit) { playback.connect() }
                DisposableEffect(Unit) {
                    onDispose { playback.release() }
                }

                // Restore the last queue paused, never autoplaying.
                var restored by remember { mutableStateOf(false) }
                LaunchedEffect(playbackState.connected) {
                    if (playbackState.connected && !restored) {
                        restored = true
                        val tracks = container.repository.allTracks()
                            .associateBy { it.hash }
                        playback.restoreLastQueue { id ->
                            tracks[id]?.toPlaybackTrack(container.storage)
                        }
                    }
                }

                MusikaAppShell(
                    container = container,
                    playback = playback,
                    playbackState = playbackState,
                )
            }
        }
    }
}
