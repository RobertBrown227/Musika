package io.github.musika.mobile.ui.placeholders

import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Sync
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.R
import io.github.musika.mobile.design.MusikaSizes
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.components.ArtworkBackdrop
import io.github.musika.mobile.design.components.ArtworkCard
import io.github.musika.mobile.design.components.MusikaPagedGrid
import io.github.musika.mobile.design.components.MusikaToolbar
import io.github.musika.mobile.design.components.PlaylistRow
import io.github.musika.mobile.design.components.SectionHeader
import io.github.musika.mobile.design.components.TrackRow
import io.github.musika.mobile.design.rememberMusikaHaptics
import io.github.musika.mobile.ui.navigation.MusikaTab

private enum class LibraryFilter(val label: String) {
    Albums("Albums"),
    Artists("Artists"),
    Songs("Songs"),
    Playlists("Playlists"),
}

/**
 * Library landing screen placeholder: real layout, in-memory data.
 *
 * TODO(T3.5): replace the fixture lists with paged Room queries, route cards to
 * album/artist detail and drive the play control from Media3. The toolbar,
 * filter row, grid and row components stay as they are.
 */
@Composable
fun LibraryPlaceholder(
    modifier: Modifier = Modifier,
    onNavigate: (MusikaTab) -> Unit = {},
    onItemClick: () -> Unit = {},
) {
    var filter by rememberSaveable { mutableStateOf(LibraryFilter.Albums) }
    val haptics = rememberMusikaHaptics()

    Column(modifier = modifier.fillMaxSize()) {
        MusikaToolbar(
            title = "Library",
            subtitle = "1,248 songs · 96 albums",
            actions = {
                IconButton(onClick = { onNavigate(MusikaTab.Search) }) {
                    Icon(
                        imageVector = Icons.Outlined.Search,
                        contentDescription = stringResource(R.string.action_search),
                    )
                }
                IconButton(onClick = { onNavigate(MusikaTab.Sync) }) {
                    Icon(
                        imageVector = Icons.Outlined.Sync,
                        contentDescription = stringResource(R.string.action_sync),
                    )
                }
            },
        )

        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState())
                .padding(horizontal = MusikaSpacing.screen),
            horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
        ) {
            LibraryFilter.entries.forEach { entry ->
                val selected = entry == filter
                FilterChip(
                    selected = selected,
                    onClick = {
                        filter = entry
                        haptics.selection()
                    },
                    label = { Text(text = entry.label) },
                    leadingIcon = if (selected) {
                        {
                            Icon(
                                imageVector = Icons.Filled.Check,
                                contentDescription = null,
                                modifier = Modifier.size(FilterChipDefaults.IconSize),
                            )
                        }
                    } else {
                        null
                    },
                )
            }
        }

        Spacer(modifier = Modifier.height(MusikaSpacing.sm))

        when (filter) {
            LibraryFilter.Albums -> AlbumsContent(onItemClick = onItemClick)
            LibraryFilter.Artists -> ArtistsContent(onItemClick = onItemClick)
            LibraryFilter.Songs -> SongsContent()
            LibraryFilter.Playlists -> PlaylistsContent(onItemClick = onItemClick)
        }
    }
}

@Composable
private fun AlbumsContent(onItemClick: () -> Unit) {
    Column(modifier = Modifier.fillMaxSize()) {
        SectionHeader(
            title = "Recently added",
            supportingText = "10 of 96 albums · newest first",
            modifier = Modifier.padding(horizontal = MusikaSpacing.screen),
        )
        MusikaPagedGrid(
            items = DummyLibrary.albums,
            key = { it.id },
            modifier = Modifier.weight(1f),
            columns = 2,
        ) { album ->
            ArtworkCard(
                title = album.title,
                subtitle = "${album.artist} · ${album.year}",
                seed = album.seed,
                onClick = onItemClick,
            )
        }
    }
}

@Composable
private fun ArtistsContent(onItemClick: () -> Unit) {
    Column(modifier = Modifier.fillMaxSize()) {
        SectionHeader(
            title = "Artists",
            supportingText = "42 artists in your library",
            modifier = Modifier.padding(horizontal = MusikaSpacing.screen),
        )
        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(
                start = MusikaSpacing.screen,
                end = MusikaSpacing.screen,
                bottom = MusikaSpacing.xxl,
            ),
            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.xs),
        ) {
            items(DummyLibrary.artists, key = { it.id }) { artist ->
                ArtistRow(
                    name = artist.name,
                    detail = "${artist.albumCount} albums · ${artist.songCount} songs",
                    seed = artist.seed,
                    onClick = onItemClick,
                )
            }
        }
    }
}

@Composable
private fun ArtistRow(
    name: String,
    detail: String,
    seed: Int,
    onClick: () -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 72.dp)
            .clip(MaterialTheme.shapes.medium)
            .clickable(onClickLabel = name, onClick = onClick)
            .padding(horizontal = MusikaSpacing.sm, vertical = MusikaSpacing.xs),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
    ) {
        ArtworkBackdrop(
            seed = seed,
            modifier = Modifier.size(56.dp),
            shape = CircleShape,
            showMotif = false,
        )
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = name,
                style = MaterialTheme.typography.titleMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = detail,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        Icon(
            imageVector = Icons.Filled.ChevronRight,
            contentDescription = null,
            tint = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun SongsContent() {
    val haptics = rememberMusikaHaptics()
    var playingId by rememberSaveable { mutableIntStateOf(DummyLibrary.nowPlaying.id) }

    Column(modifier = Modifier.fillMaxSize()) {
        SectionHeader(
            title = "All songs",
            supportingText = "1,248 songs · A to Z",
            modifier = Modifier.padding(horizontal = MusikaSpacing.screen),
        )
        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(
                start = MusikaSpacing.screen,
                end = MusikaSpacing.screen,
                bottom = MusikaSpacing.xxl,
            ),
            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.xs),
        ) {
            items(DummyLibrary.tracks, key = { it.id }) { track ->
                TrackRow(
                    title = track.title,
                    artist = track.artist,
                    durationLabel = track.durationLabel,
                    seed = track.seed,
                    playing = track.id == playingId,
                    onClick = {
                        playingId = track.id
                        haptics.play()
                    },
                    onPlay = {
                        playingId = track.id
                        haptics.play()
                    },
                )
            }
        }
    }
}

@Composable
private fun PlaylistsContent(onItemClick: () -> Unit) {
    Column(modifier = Modifier.fillMaxSize()) {
        SectionHeader(
            title = "Your playlists",
            supportingText = "6 of 34 playlists · synced from Musika",
            modifier = Modifier.padding(horizontal = MusikaSpacing.screen),
        )
        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(
                horizontal = MusikaSpacing.screen,
                vertical = MusikaSpacing.xs,
            ),
            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.xs),
        ) {
            items(DummyLibrary.playlists, key = { it.id }) { playlist ->
                PlaylistRow(
                    name = playlist.name,
                    trackCount = playlist.trackCount,
                    seeds = playlist.seeds,
                    smart = playlist.smart,
                    onClick = onItemClick,
                )
            }
        }
    }
}
