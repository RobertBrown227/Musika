package io.github.musika.mobile.ui.placeholders

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.tooling.preview.Preview
import io.github.musika.mobile.ui.theme.MusikaTheme

/**
 * Studio previews for the T3.2 placeholders. They use the designed fallback
 * scheme (no dynamic colour) so screenshots are comparable across machines.
 */

@Preview(name = "Library", showBackground = true, widthDp = 400, heightDp = 900)
@Composable
private fun LibraryPreview() {
    MusikaTheme(dynamicColor = false, darkTheme = false) {
        LibraryPlaceholder(modifier = Modifier.fillMaxSize())
    }
}

@Preview(name = "Library dark", showBackground = true, widthDp = 400, heightDp = 900)
@Composable
private fun LibraryDarkPreview() {
    MusikaTheme(dynamicColor = false, darkTheme = true) {
        LibraryPlaceholder(modifier = Modifier.fillMaxSize())
    }
}

@Preview(name = "Search", showBackground = true, widthDp = 400, heightDp = 900)
@Composable
private fun SearchPreview() {
    MusikaTheme(dynamicColor = false, darkTheme = false) {
        SearchPlaceholder(modifier = Modifier.fillMaxSize())
    }
}

@Preview(name = "Playlists", showBackground = true, widthDp = 400, heightDp = 900)
@Composable
private fun PlaylistsPreview() {
    MusikaTheme(dynamicColor = false, darkTheme = false) {
        PlaylistsPlaceholder(modifier = Modifier.fillMaxSize())
    }
}

@Preview(name = "Sync", showBackground = true, widthDp = 400, heightDp = 900)
@Composable
private fun SyncPreview() {
    MusikaTheme(dynamicColor = false, darkTheme = false) {
        SyncPlaceholder(modifier = Modifier.fillMaxSize())
    }
}

@Preview(name = "Now Playing", showBackground = true, widthDp = 400, heightDp = 900)
@Composable
private fun NowPlayingPreview() {
    MusikaTheme(dynamicColor = false, darkTheme = true) {
        NowPlayingPlaceholder(modifier = Modifier.fillMaxSize())
    }
}

@Preview(name = "Mini player", showBackground = true, widthDp = 400)
@Composable
private fun MiniPlayerPreview() {
    MusikaTheme(dynamicColor = false, darkTheme = false) {
        MiniPlayerPlaceholder()
    }
}
