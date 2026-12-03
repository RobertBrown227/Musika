package io.github.musika.mobile.ui.navigation

import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.core.tween
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.navigation.NavHostController
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import io.github.musika.mobile.design.LocalMusikaMotion
import io.github.musika.mobile.design.MusikaEasing
import io.github.musika.mobile.ui.placeholders.LibraryPlaceholder
import io.github.musika.mobile.ui.placeholders.NowPlayingPlaceholder
import io.github.musika.mobile.ui.placeholders.PlaylistsPlaceholder
import io.github.musika.mobile.ui.placeholders.SearchPlaceholder
import io.github.musika.mobile.ui.placeholders.SyncPlaceholder

/**
 * Navigation graph for the shell.
 *
 * Tabs cross-fade; Now Playing slides up over them. All durations come from the
 * motion tokens and collapse to an instant switch under Reduce motion.
 *
 * TODO(T3.5): add album/artist/playlist detail routes and pass real screens in.
 */
@Composable
fun MusikaNavHost(
    navController: NavHostController,
    modifier: Modifier = Modifier,
    onNavigateToTab: (MusikaTab) -> Unit = {},
    onItemClick: () -> Unit = {},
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
                fadeIn(tween(motion.standardMillis, easing = MusikaEasing.Standard))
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
            LibraryPlaceholder(
                onNavigate = onNavigateToTab,
                onItemClick = onItemClick,
            )
        }
        composable(MusikaTab.Search.route) {
            SearchPlaceholder()
        }
        composable(MusikaTab.Playlists.route) {
            PlaylistsPlaceholder(onItemClick = onItemClick)
        }
        composable(MusikaTab.Sync.route) {
            SyncPlaceholder()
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
                NowPlayingPlaceholder(
                    onClose = { navController.popBackStack() },
                )
            }
        }
    }
}
