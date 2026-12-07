package io.github.musika.mobile.ui.placeholders

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.R
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.components.MusikaToolbar
import io.github.musika.mobile.design.components.PlaylistRow
import io.github.musika.mobile.design.components.SectionHeader

/**
 * Playlists placeholder: synced playlists in order, smart playlists as
 * snapshots. FAB/create is present but inert until T3.5 and playlist sync land.
 */
@Composable
fun PlaylistsPlaceholder(
    modifier: Modifier = Modifier,
    onItemClick: () -> Unit = {},
) {
    Column(modifier = modifier.fillMaxSize()) {
        MusikaToolbar(
            title = "Playlists",
            subtitle = "34 playlists · synced from Rob's Pixel 8",
            actions = {
                IconButton(onClick = { /* TODO(T3.5): create-playlist sheet */ }) {
                    Icon(
                        imageVector = Icons.Outlined.Add,
                        contentDescription = stringResource(R.string.action_create),
                    )
                }
            },
        )
        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(
                start = MusikaSpacing.screen,
                end = MusikaSpacing.screen,
                top = MusikaSpacing.xs,
                bottom = MusikaSpacing.xxl,
            ),
            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.xs),
        ) {
            item {
                SectionHeader(
                    title = "Your playlists",
                    supportingText = "In the order the desktop sent them",
                )
            }
            items(DummyLibrary.playlists, key = { it.id }) { playlist ->
                PlaylistRow(
                    name = playlist.name,
                    trackCount = playlist.trackCount,
                    seeds = playlist.seeds,
                    smart = playlist.smart,
                    onClick = onItemClick,
                )
            }
            item {
                Row(
                    modifier = Modifier.padding(
                        start = MusikaSpacing.sm,
                        end = MusikaSpacing.sm,
                        top = MusikaSpacing.lg,
                    ),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.Info,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.size(18.dp),
                    )
                    Text(
                        text = "Smart playlists arrive as snapshots. Playlist editing is " +
                            "desktop-only in this release.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
    }
}
