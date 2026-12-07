package io.github.musika.mobile.ui.placeholders

import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.R
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.components.ArtworkBackdrop
import io.github.musika.mobile.design.components.EmptyState
import io.github.musika.mobile.design.components.SectionHeader
import io.github.musika.mobile.design.components.TrackRow
import io.github.musika.mobile.design.rememberMusikaHaptics
import androidx.compose.material.icons.outlined.MusicNote

/**
 * Search placeholder: a real text field filtering in-memory fixtures, plus
 * recent searches and a genre browse grid. No network and no database.
 *
 * TODO(T3.5): swap the fixture filter for `SearchRepository` (Room FTS) and
 * route results to album/artist/playlist detail.
 */
@Composable
fun SearchPlaceholder(
    modifier: Modifier = Modifier,
) {
    var query by rememberSaveable { mutableStateOf("") }
    var playingId by rememberSaveable { mutableStateOf<Int?>(null) }
    val haptics = rememberMusikaHaptics()

    Column(
        modifier = modifier
            .fillMaxSize()
            .statusBarsPadding(),
    ) {
        Text(
            text = "Search",
            style = MaterialTheme.typography.headlineMedium,
            modifier = Modifier.padding(
                start = MusikaSpacing.screen,
                end = MusikaSpacing.screen,
                top = MusikaSpacing.lg,
            ),
        )
        OutlinedTextField(
            value = query,
            onValueChange = { query = it },
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = MusikaSpacing.screen, vertical = MusikaSpacing.md),
            placeholder = { Text(text = "Songs, albums and artists") },
            leadingIcon = {
                Icon(
                    imageVector = Icons.Outlined.Search,
                    contentDescription = null,
                )
            },
            trailingIcon = {
                if (query.isNotEmpty()) {
                    IconButton(onClick = { query = "" }) {
                        Icon(
                            imageVector = Icons.Filled.Close,
                            contentDescription = stringResource(R.string.cd_clear_search),
                        )
                    }
                }
            },
            singleLine = true,
            shape = MaterialTheme.shapes.extraLarge,
            colors = OutlinedTextFieldDefaults.colors(
                focusedContainerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
                unfocusedContainerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
                focusedBorderColor = Color.Transparent,
                unfocusedBorderColor = Color.Transparent,
            ),
        )

        if (query.isBlank()) {
            BrowseContent(
                onRecentClick = {
                    query = it
                    haptics.selection()
                },
            )
        } else {
            val results = remember(query) {
                val needle = query.trim()
                DummyLibrary.tracks.filter { track ->
                    track.title.contains(needle, ignoreCase = true) ||
                        track.artist.contains(needle, ignoreCase = true) ||
                        track.album.contains(needle, ignoreCase = true)
                }
            }
            if (results.isEmpty()) {
                Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
                    EmptyState(
                        icon = Icons.Outlined.MusicNote,
                        title = "No results",
                        message = "Nothing in your library matches “${query.trim()}”. " +
                            "Try a song, album or artist name.",
                    )
                }
            } else {
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(
                        start = MusikaSpacing.screen,
                        end = MusikaSpacing.screen,
                        bottom = MusikaSpacing.xxl,
                    ),
                    verticalArrangement = Arrangement.spacedBy(MusikaSpacing.xs),
                ) {
                    item {
                        SectionHeader(
                            title = "Songs",
                            supportingText = "${results.size} matches",
                        )
                    }
                    items(results, key = { it.id }) { track ->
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
    }
}

@Composable
private fun BrowseContent(onRecentClick: (String) -> Unit) {
    Column(modifier = Modifier.fillMaxSize()) {
        SectionHeader(
            title = "Recent searches",
            modifier = Modifier.padding(horizontal = MusikaSpacing.screen),
        )
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState())
                .padding(horizontal = MusikaSpacing.screen),
            horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
        ) {
            DummyLibrary.recentSearches.forEach { term ->
                AssistChip(
                    onClick = { onRecentClick(term) },
                    label = { Text(text = term) },
                )
            }
        }

        Spacer(modifier = Modifier.height(MusikaSpacing.lg))

        SectionHeader(
            title = "Browse all",
            supportingText = "Genres in your synced library",
            modifier = Modifier.padding(horizontal = MusikaSpacing.screen),
        )
        LazyVerticalGrid(
            columns = GridCells.Fixed(2),
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(
                start = MusikaSpacing.screen,
                end = MusikaSpacing.screen,
                top = MusikaSpacing.xs,
                bottom = MusikaSpacing.xxl,
            ),
            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
            horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
        ) {
            items(DummyLibrary.genres.size) { index ->
                val (name, seed) = DummyLibrary.genres[index]
                GenreTile(name = name, seed = seed)
            }
        }
    }
}

@Composable
private fun GenreTile(name: String, seed: Int) {
    ArtworkBackdrop(
        seed = seed,
        modifier = Modifier
            .fillMaxWidth()
            .aspectRatio(1.55f)
            .clickable(onClickLabel = "Browse $name", onClick = {}),
        shape = MaterialTheme.shapes.medium,
        showMotif = false,
    ) {
        Text(
            text = name,
            style = MaterialTheme.typography.titleMedium,
            color = Color.White,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier
                .align(Alignment.BottomStart)
                .padding(MusikaSpacing.md),
        )
    }
}
