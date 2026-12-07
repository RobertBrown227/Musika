package io.github.musika.mobile.ui.navigation

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.NavHostController
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import io.github.musika.mobile.data.AppContainer
import io.github.musika.mobile.data.TrackEntity
import io.github.musika.mobile.playback.PlaybackController
import io.github.musika.mobile.playback.PlaybackUiState
import io.github.musika.mobile.ui.components.MiniPlayer
import io.github.musika.mobile.ui.queue.LocalQueuePeek
import io.github.musika.mobile.ui.queue.QueuePeekHost
import io.github.musika.mobile.ui.queue.QueuePeekState
import io.github.musika.mobile.ui.theme.MusikaSystemBars

/**
 * Single-activity app shell: scaffold, bottom navigation, persistent mini
 * player and nav host.
 *
 * Insets: the Scaffold itself does not apply window insets. Each screen's
 * TopAppBar consumes the status bar, the NavigationBar consumes the navigation
 * bar, and Now Playing pads itself.
 *
 * Predictive back: targetSdk 36 enables the system back animation. The tab
 * navigation below uses `popUpTo`/`saveState`, so back from Search, Playlists or
 * Sync returns to Library through the normal NavController transition.
 */
@Composable
fun MusikaAppShell(
    container: AppContainer,
    playback: PlaybackController,
    playbackState: PlaybackUiState,
    modifier: Modifier = Modifier,
    navigation: MobileNavigation = rememberMobileNavigation(),
) {
    val navController = rememberNavController()
    val backStackEntry by navController.currentBackStackEntryAsState()
    val route = backStackEntry?.destination?.route

    LaunchedEffect(backStackEntry) {
        navigation.onRouteChanged(route)
    }

    val showBars = navigation.isTabRoot
    val showChrome = !MusikaRoutes.hidesChrome(route)
    val currentTab = navigation.currentTab
    // The mini player tints itself from the record, so it needs the real cached
    // cover path rather than the MediaItem's content URI.
    var currentTrack by remember { mutableStateOf<TrackEntity?>(null) }
    LaunchedEffect(playbackState.currentMediaId) {
        currentTrack = playbackState.currentMediaId?.let { container.repository.track(it) }
    }

    // Dark icons on light surfaces, light icons on dark surfaces. Now Playing is
    // a dark full-screen route in both themes, so force light icons there.
    MusikaSystemBars(forceDark = !showChrome)

    val queuePeek = remember { QueuePeekState() }

    androidx.compose.foundation.layout.Box(modifier = modifier.fillMaxSize()) {
    androidx.compose.runtime.CompositionLocalProvider(
        LocalQueuePeek provides queuePeek,
    ) {
    Scaffold(
        modifier = Modifier.fillMaxSize(),
        containerColor = MaterialTheme.colorScheme.surface,
        contentWindowInsets = WindowInsets(0, 0, 0, 0),
        bottomBar = {
            if (showChrome) {
                Column {
                    androidx.compose.animation.AnimatedVisibility(
                        visible = playbackState.currentMediaId != null,
                        enter = androidx.compose.animation.fadeIn(
                            androidx.compose.animation.core.tween(220),
                        ) + androidx.compose.animation.slideInVertically(
                            androidx.compose.animation.core.tween(260),
                            initialOffsetY = { it / 2 },
                        ),
                        exit = androidx.compose.animation.fadeOut(
                            androidx.compose.animation.core.tween(140),
                        ) + androidx.compose.animation.slideOutVertically(
                            androidx.compose.animation.core.tween(180),
                            targetOffsetY = { it / 2 },
                        ),
                    ) {
                        MiniPlayerSlot {
                            MiniPlayer(
                                state = playbackState,
                                artPath = currentTrack?.artPath,
                                onOpen = { navController.navigate(MusikaRoutes.NowPlaying) },
                                onToggle = { playback.togglePlayPause() },
                                onNext = { playback.next() },
                            )
                        }
                    }
                    if (showBars) {
                        MusikaBottomBar(
                            currentTab = currentTab,
                            onSelect = { tab -> navController.navigateToTab(tab) },
                        )
                    }
                }
            }
        },
    ) { innerPadding ->
        MusikaNavHost(
            navController = navController,
            container = container,
            repository = container.repository,
            storage = container.storage,
            playback = playback,
            playbackState = playbackState,
            modifier = Modifier.padding(innerPadding),
            onNavigateToTab = { tab -> navController.navigateToTab(tab) },
        )
    }
    }
    QueuePeekHost(state = queuePeek, playback = playback, repository = container.repository)
    }
}

/**
 * Standard single-top tab navigation: keeps one copy of each tab, restores its
 * scroll state and pops back to the start destination so system back from a
 * secondary tab lands on Library.
 */
private fun NavHostController.navigateToTab(tab: MusikaTab) {
    navigate(tab.route) {
        popUpTo(graph.findStartDestination().id) {
            saveState = true
        }
        launchSingleTop = true
        restoreState = true
    }
}
