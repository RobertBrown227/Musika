package io.github.musika.mobile.ui.navigation

import androidx.annotation.StringRes
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.LibraryMusic
import androidx.compose.material.icons.automirrored.filled.QueueMusic
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Sync
import androidx.compose.material.icons.outlined.LibraryMusic
import androidx.compose.material.icons.automirrored.outlined.QueueMusic
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Sync
import androidx.compose.ui.graphics.vector.ImageVector
import io.github.musika.mobile.R

/**
 * Top-level destinations in the bottom bar.
 *
 * The filled icon is used for the selected item in addition to the selection
 * indicator and label weight, so the active tab never relies on colour alone.
 */
enum class MusikaTab(
    val route: String,
    @StringRes val labelRes: Int,
    val icon: ImageVector,
    val selectedIcon: ImageVector,
) {
    Library(
        route = "library",
        labelRes = R.string.tab_library,
        icon = Icons.Outlined.LibraryMusic,
        selectedIcon = Icons.Filled.LibraryMusic,
    ),
    Search(
        route = "search",
        labelRes = R.string.tab_search,
        icon = Icons.Outlined.Search,
        selectedIcon = Icons.Filled.Search,
    ),
    Playlists(
        route = "playlists",
        labelRes = R.string.tab_playlists,
        icon = Icons.AutoMirrored.Outlined.QueueMusic,
        selectedIcon = Icons.AutoMirrored.Filled.QueueMusic,
    ),
    Sync(
        route = "sync",
        labelRes = R.string.tab_sync,
        icon = Icons.Outlined.Sync,
        selectedIcon = Icons.Filled.Sync,
    ),
    ;

    companion object {
        fun fromRoute(route: String?): MusikaTab? = entries.firstOrNull { it.route == route }
    }
}

/** Routes that are not bottom-bar tabs. */
object MusikaRoutes {
    const val NowPlaying = "now_playing"

    // TODO(T3.5): album/{albumId}, artist/{artistId}, playlist/{playlistId} and
    // the search result detail routes live alongside this object.
}
