package io.github.musika.mobile.ui.navigation

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.NavHostController
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import io.github.musika.mobile.ui.placeholders.MiniPlayerPlaceholder
import io.github.musika.mobile.ui.theme.MusikaSystemBars

/**
 * Single-activity app shell: scaffold, bottom navigation, persistent mini
 * player and nav host.
 *
 * Insets: the Scaffold itself does not apply window insets. Each screen's
 * TopAppBar consumes the status bar, the NavigationBar consumes the navigation
 * bar, and Now Playing pads itself. The mini player floats above the bar and
 * hides with it on non-tab routes.
 *
 * Predictive back: targetSdk 36 enables the system back animation. The tab
 * navigation below uses `popUpTo`/`saveState`, so back from Search, Playlists or
 * Sync returns to Library through the normal NavController transition — no
 * custom BackHandler intercepts the gesture.
 */
@Composable
fun MusikaAppShell(
    modifier: Modifier = Modifier,
    navigation: MobileNavigation = rememberMobileNavigation(),
) {
    val navController = rememberNavController()
    val backStackEntry by navController.currentBackStackEntryAsState()

    LaunchedEffect(backStackEntry) {
        navigation.onRouteChanged(backStackEntry?.destination?.route)
    }

    val showBars = navigation.isTabRoot
    val currentTab = navigation.currentTab

    // Dark icons on light surfaces, light icons on dark surfaces. Now Playing is
    // a dark full-screen route in both themes, so force light icons there.
    MusikaSystemBars(forceDark = !showBars)

    Scaffold(
        modifier = modifier.fillMaxSize(),
        containerColor = MaterialTheme.colorScheme.surface,
        contentWindowInsets = WindowInsets(0, 0, 0, 0),
        bottomBar = {
            if (showBars) {
                Column {
                    // TODO(T3.4/T3.5): replace with the real mini player and
                    // omit it entirely when there is no queue.
                    MiniPlayerSlot {
                        MiniPlayerPlaceholder(
                            onClick = { navController.navigate(MusikaRoutes.NowPlaying) },
                        )
                    }
                    MusikaBottomBar(
                        currentTab = currentTab,
                        onSelect = { tab -> navController.navigateToTab(tab) },
                    )
                }
            }
        },
    ) { innerPadding ->
        MusikaNavHost(
            navController = navController,
            modifier = Modifier.padding(innerPadding),
            onNavigateToTab = { tab -> navController.navigateToTab(tab) },
        )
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
