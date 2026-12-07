package io.github.musika.mobile.ui.library

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.paging.LoadState
import androidx.paging.Pager
import androidx.paging.PagingConfig
import androidx.paging.compose.collectAsLazyPagingItems
import io.github.musika.mobile.data.LibraryRepository
import io.github.musika.mobile.data.LibraryStorage
import io.github.musika.mobile.data.SearchHit
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.components.LoadingRows
import io.github.musika.mobile.playback.PlaybackController
import io.github.musika.mobile.ui.components.CoverArt
import io.github.musika.mobile.ui.components.playTracks
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * Local-only search across songs, albums, artists and playlists. The query is
 * debounced and each keystroke restarts a paged Room query.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SearchScreen(
    repository: LibraryRepository,
    storage: LibraryStorage,
    playback: PlaybackController,
    onOpenAlbum: (String) -> Unit,
    onOpenArtist: (String) -> Unit,
    onOpenPlaylist: (Long) -> Unit,
    modifier: Modifier = Modifier,
) {
    var query by rememberSaveable { mutableStateOf("") }
    var debounced by remember { mutableStateOf("") }
    val scope = androidx.compose.runtime.rememberCoroutineScope()

    LaunchedEffect(query) {
        delay(250)
        debounced = query.trim()
    }

    Column(modifier = modifier.fillMaxSize()) {
        TopAppBar(title = { Text("Search") })
        OutlinedTextField(
            value = query,
            onValueChange = { query = it },
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = MusikaSpacing.screen),
            placeholder = { Text("Songs, albums, artists, playlists") },
            leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null) },
            singleLine = true,
        )
        if (debounced.isBlank()) {
            EmptySearchHint()
            return@Column
        }
        val pager = remember(debounced) {
            Pager(PagingConfig(pageSize = 40, enablePlaceholders = false)) {
                repository.search(debounced)
            }
        }
        val hits = pager.flow.collectAsLazyPagingItems()
        if (hits.loadState.refresh is LoadState.Loading && hits.itemCount == 0) {
            LoadingRows()
            return@Column
        }
        LazyColumn(
            contentPadding = PaddingValues(
                horizontal = MusikaSpacing.screen,
                vertical = MusikaSpacing.md,
            ),
            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.xs),
        ) {
            items(count = hits.itemCount) { index ->
                hits[index]?.let { hit ->
                    SearchResultRow(
                        hit = hit,
                        onClick = {
                            when (hit.kind) {
                                SearchHit.KIND_ALBUM -> onOpenAlbum(hit.id)
                                SearchHit.KIND_ARTIST -> onOpenArtist(hit.id)
                                SearchHit.KIND_PLAYLIST ->
                                    hit.id.toLongOrNull()?.let(onOpenPlaylist)
                                SearchHit.KIND_TRACK -> scope.launch {
                                    val track = repository.track(hit.id) ?: return@launch
                                    playTracks(playback, storage, listOf(track))
                                }
                            }
                        },
                    )
                }
            }
        }
    }
}

@Composable
private fun SearchResultRow(hit: SearchHit, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClickLabel = hit.title, onClick = onClick)
            .padding(vertical = MusikaSpacing.sm),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
    ) {
        CoverArt(
            artPath = hit.artPath,
            seed = hit.id.hashCode(),
            modifier = Modifier.size(48.dp),
        )
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = hit.title,
                style = MaterialTheme.typography.titleMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = listOfNotNull(
                    hit.kind.replaceFirstChar { it.uppercase() },
                    hit.subtitle?.takeIf { it.isNotBlank() },
                ).joinToString(" · "),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun EmptySearchHint() {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(MusikaSpacing.xxl),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
    ) {
        Text(
            "Find anything in your library",
            style = MaterialTheme.typography.titleMedium,
        )
        Text(
            "Search stays on this phone.",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}
