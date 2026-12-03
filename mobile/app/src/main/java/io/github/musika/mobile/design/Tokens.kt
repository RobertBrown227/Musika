package io.github.musika.mobile.design

import androidx.compose.ui.unit.dp

/**
 * Layout tokens for Musika Mobile.
 *
 * These are deliberately plain values rather than MaterialTheme extensions: the
 * screens compose them directly, so a change here moves every surface at once.
 * The scale is a 4dp grid with a generous top end for the "large art, generous
 * spacing" rule in `docs/plan-1.6.md` §5.
 */
object MusikaSpacing {
    val xxs = 2.dp
    val xs = 4.dp
    val sm = 8.dp
    val md = 12.dp
    val lg = 16.dp
    val xl = 24.dp
    val xxl = 32.dp
    val xxxl = 48.dp

    /** Horizontal gutter used by every screen and list. */
    val screen = 20.dp

    /** Gap between two major sections on a page. */
    val section = 28.dp

    /** Gap between a section header and its content. */
    val header = 12.dp
}

/** Sizes that repeat across screens and must stay in step. */
object MusikaSizes {
    /** Minimum touch target, per Android accessibility guidance. */
    val minTouchTarget = 48.dp

    /** Mini player row height. */
    val miniPlayer = 64.dp

    /** Compact artwork (track rows, mini player). */
    val artworkSmall = 48.dp

    /** Playlist / artist row artwork. */
    val artworkMedium = 64.dp

    /** Transport play button. */
    val transportButton = 64.dp

    /** Album grid gap; the grid uses spacing, not padding, between tiles. */
    val gridGap = 16.dp

    /** Bottom bar icon size. */
    val barIcon = 24.dp
}
