package io.github.musika.mobile.ui.navigation

import android.net.Uri
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.fadeIn
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.core.tween
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.navArgument
import io.github.musika.mobile.data.AppContainer
import io.github.musika.mobile.data.LibraryRepository
import io.github.musika.mobile.data.LibraryStorage
import io.github.musika.mobile.design.LocalMusikaMotion
import io.github.musika.mobile.design.MusikaEasing
import io.github.musika.mobile.playback.PlaybackController
import io.github.musika.mobile.playback.PlaybackUiState
import io.github.musika.mobile.ui.library.AlbumDetailScreen
import io.github.musika.mobile.ui.library.ArtistDetailScreen
import io.github.musika.mobile.ui.library.LibraryScreen
import io.github.musika.mobile.ui.library.PlaylistDetailScreen
import io.github.musika.mobile.ui.library.PlaylistsScreen
import io.github.musika.mobile.ui.queue.QueueScreen
import io.github.musika.mobile.ui.library.SearchScreen
import io.github.musika.mobile.ui.nowplaying.NowPlayingScreen
import io.github.musika.mobile.ui.sync.SyncScreen

/**
 * Navigation graph for the shell.
 *
 * Tabs cross-fade; detail routes push and Now Playing slides up over them. All
 * durations come from the motion tokens and collapse to an instant switch under
 * Reduce motion.
 */
@Composable
fun MusikaNavHost(
    navController: NavHostController,
    container: AppContainer,
    repository: LibraryRepository,
    storage: LibraryStorage,
    playback: PlaybackController,
    playbackState: PlaybackUiState,
    modifier: Modifier = Modifier,
    onNavigateToTab: (MusikaTab) -> Unit = {},
) {
    val motion = LocalMusikaMotion.current

    NavHost(
        navController = navController,
        startDestination = MusikaTab.Library.route,
        modifier = modifier,
        enterTransition = {
            if (motion.reduceMotion) {
                EnterTransition.None
            } else {
                fadeIn(tween(motion.standardMillis, easing = MusikaEasing.Standard)) +
                    slideInHorizontally(
                        animationSpec = tween(motion.standardMillis, easing = MusikaEasing.Standard),
                        initialOffsetX = { it / 28 },
                    )
            }
        },
        exitTransition = {
            if (motion.reduceMotion) {
                ExitTransition.None
            } else {
                fadeOut(tween(motion.quickMillis, easing = MusikaEasing.Standard))
            }
        },
        popEnterTransition = {
            if (motion.reduceMotion) {
                EnterTransition.None
            } else {
                fadeIn(tween(motion.quickMillis, easing = MusikaEasing.Standard))
            }
        },
        popExitTransition = {
            if (motion.reduceMotion) {
                ExitTransition.None
            } else {
                fadeOut(tween(motion.quickMillis, easing = MusikaEasing.Standard))
            }
        },
    ) {
        composable(MusikaTab.Library.route) {
            LibraryScreen(
                repository = repository,
                storage = storage,
                playback = playback,
                playbackState = playbackState,
                onOpenAlbum = { navController.navigate(MusikaRoutes.album(it)) },
                onOpenArtist = { navController.navigate(MusikaRoutes.artist(it)) },
                onOpenPlaylist = { navController.navigate(MusikaRoutes.playlist(it)) },
            )
        }
        composable(MusikaTab.Search.route) {
            SearchScreen(
                repository = repository,
                storage = storage,
                playback = playback,
                onOpenAlbum = { navController.navigate(MusikaRoutes.album(it)) },
                onOpenArtist = { navController.navigate(MusikaRoutes.artist(it)) },
                onOpenPlaylist = { navController.navigate(MusikaRoutes.playlist(it)) },
            )
        }
        composable(MusikaTab.Playlists.route) {
            PlaylistsScreen(
                repository = repository,
                onOpenPlaylist = { navController.navigate(MusikaRoutes.playlist(it)) },
            )
        }
        composable(MusikaTab.Queue.route) {
            QueueScreen(
                playback = playback,
                repository = repository,
                onOpenNowPlaying = { navController.navigate(MusikaRoutes.NowPlaying) },
            )
        }
        composable(MusikaTab.Sync.route) {
            SyncScreen(container = container)
        }

        composable(
            route = MusikaRoutes.Album,
            arguments = listOf(
                navArgument(MusikaRoutes.ArgAlbumId) { type = NavType.StringType },
            ),
        ) { entry ->
            val id = Uri.decode(entry.arguments?.getString(MusikaRoutes.ArgAlbumId).orEmpty())
            AlbumDetailScreen(
                albumId = id,
                repository = repository,
                storage = storage,
                playback = playback,
                playbackState = playbackState,
                onBack = { navController.popBackStack() },
            )
        }
        composable(
            route = MusikaRoutes.Artist,
            arguments = listOf(
                navArgument(MusikaRoutes.ArgArtistName) { type = NavType.StringType },
            ),
        ) { entry ->
            val name = Uri.decode(entry.arguments?.getString(MusikaRoutes.ArgArtistName).orEmpty())
            ArtistDetailScreen(
                artistName = name,
                repository = repository,
                storage = storage,
                playback = playback,
                playbackState = playbackState,
                onBack = { navController.popBackStack() },
            )
        }
        composable(
            route = MusikaRoutes.Playlist,
            arguments = listOf(
                navArgument(MusikaRoutes.ArgPlaylistId) { type = NavType.LongType },
            ),
        ) { entry ->
            val id = entry.arguments?.getLong(MusikaRoutes.ArgPlaylistId) ?: 0L
            PlaylistDetailScreen(
                playlistId = id,
                repository = repository,
                storage = storage,
                playback = playback,
                playbackState = playbackState,
                onBack = { navController.popBackStack() },
            )
        }

        composable(
            route = MusikaRoutes.NowPlaying,
            enterTransition = {
                if (motion.reduceMotion) {
                    EnterTransition.None
                } else {
                    slideInVertically(
                        animationSpec = tween(
                            durationMillis = motion.emphasizedMillis,
                            easing = MusikaEasing.EmphasizedDecelerate,
                        ),
                    ) { fullHeight -> fullHeight } +
                        fadeIn(tween(motion.standardMillis))
                }
            },
            exitTransition = {
                if (motion.reduceMotion) {
                    ExitTransition.None
                } else {
                    slideOutVertically(
                        animationSpec = tween(
                            durationMillis = motion.standardMillis,
                            easing = MusikaEasing.EmphasizedAccelerate,
                        ),
                    ) { fullHeight -> fullHeight } +
                        fadeOut(tween(motion.quickMillis))
                }
            },
        ) {
            NowPlayingHost {
                NowPlayingScreen(
                    state = playbackState,
                    playback = playback,
                    repository = repository,
                    onClose = { navController.popBackStack() },
                )
            }
        }
    }
}
