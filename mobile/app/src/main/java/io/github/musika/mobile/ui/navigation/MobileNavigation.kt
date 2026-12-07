package io.github.musika.mobile.ui.navigation

import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue

/**
 * Navigation state that outlives configuration changes.
 *
 * The NavController stays the source of truth for the back stack; this holder
 * mirrors the current destination so the shell can decide whether the bottom
 * bar and mini player are visible (they are hidden on Now Playing) without
 * recomposing from a raw back-stack entry. Persist it with [rememberMobileNavigation].
 */
@Stable
class MobileNavigation(initialRoute: String = MusikaTab.Library.route) {
    var currentRoute: String by mutableStateOf(initialRoute)
        private set

    /** Non-null while a bottom-bar tab is the current destination. */
    val currentTab: MusikaTab?
        get() = MusikaTab.fromRoute(currentRoute)

    /** True when the current screen is a tab root (bars visible). */
    val isTabRoot: Boolean
        get() = currentTab != null

    fun onRouteChanged(route: String?) {
        if (!route.isNullOrEmpty()) currentRoute = route
    }

    companion object {
        val Saver: Saver<MobileNavigation, String> = Saver(
            save = { it.currentRoute },
            restore = { MobileNavigation(it) },
        )
    }
}

@Composable
fun rememberMobileNavigation(): MobileNavigation =
    rememberSaveable(saver = MobileNavigation.Saver) { MobileNavigation() }
