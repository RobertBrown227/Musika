package io.github.musika.mobile.ui.navigation

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier

/**
 * Seam for the full-screen Now Playing route.
 *
 * TODO(T3.5): wrap `content` in `SharedTransitionLayout`, share the cover
 * between the mini player and Now Playing, and drive the backdrop from the
 * current track's artwork. The route itself already slides up/down from the
 * nav graph, so nothing else needs to change here.
 */
@Composable
fun NowPlayingHost(
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit,
) {
    Box(modifier = modifier.fillMaxSize()) {
        content()
    }
}
