package io.github.musika.mobile.ui.library

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.QueueMusic
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.GridView
import androidx.compose.material.icons.filled.ViewModule
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.produceState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.paging.Pager
import androidx.paging.PagingConfig
import androidx.paging.compose.collectAsLazyPagingItems
import io.github.musika.mobile.data.AlbumEntity
import io.github.musika.mobile.data.ArtistEntity
import io.github.musika.mobile.data.LibraryRepository
import io.github.musika.mobile.data.LibraryStorage
import io.github.musika.mobile.data.PlaylistEntity
import io.github.musika.mobile.data.TrackEntity
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.components.LoadingRows
import io.github.musika.mobile.design.components.ShimmerBox
import io.github.musika.mobile.design.components.TrackRow
import io.github.musika.mobile.playback.PlaybackController
import io.github.musika.mobile.playback.PlaybackUiState
import io.github.musika.mobile.ui.components.CoverArt
import io.github.musika.mobile.ui.components.formatDuration
import io.github.musika.mobile.ui.components.playTracks
import io.github.musika.mobile.ui.components.toPlaybackTrack

private val PAGE = PagingConfig(pageSize = 60, prefetchDistance = 30, enablePlaceholders = false)

private enum class LibrarySection(val label: String) {
    Home("Home"),
    Albums("Albums"),
    Artists("Artists"),
    Songs("Songs"),
    Playlists("Playlists"),
}

/**
 * Library home: a section switcher over real Room data. Every list is paged,
 * so a 9k-track library never materialises at once.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun LibraryScreen(
    repository: LibraryRepository,
    storage: LibraryStorage,
    playback: PlaybackController,
    playbackState: PlaybackUiState,
    onOpenAlbum: (String) -> Unit,
    onOpenArtist: (String) -> Unit,
    onOpenPlaylist: (Long) -> Unit,
    modifier: Modifier = Modifier,
) {
    var section by rememberSaveable { mutableIntStateOf(0) }
    var bigGrid by rememberSaveable { mutableStateOf(false) }
    val current = LibrarySection.entries[section]

    Column(modifier = modifier.fillMaxSize()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .windowInsetsPadding(WindowInsets.statusBars)
                .padding(start = MusikaSpacing.screen, end = MusikaSpacing.sm, top = MusikaSpacing.sm),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            LazyRow(
                modifier = Modifier.weight(1f),
                horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
            ) {
                items(LibrarySection.entries.size) { index ->
                    val entry = LibrarySection.entries[index]
                    FilterChip(
                        selected = section == index,
                        onClick = { section = index },
                        label = { Text(entry.label) },
                        colors = FilterChipDefaults.filterChipColors(
                            selectedContainerColor = MaterialTheme.colorScheme.surfaceContainerHighest,
                            selectedLabelColor = MaterialTheme.colorScheme.onSurface,
                        ),
                    )
                }
            }
            // Only albums have a grid to enlarge; the other sections are lists.
            if (current == LibrarySection.Albums) {
                IconButton(onClick = { bigGrid = !bigGrid }) {
                    Icon(
                        imageVector = if (bigGrid) Icons.Filled.ViewModule else Icons.Filled.GridView,
                        contentDescription = if (bigGrid) {
                            "Use standard album art size"
                        } else {
                            "Use big album art"
                        },
                        tint = if (bigGrid) {
                            MaterialTheme.colorScheme.onSurface
                        } else {
                            MaterialTheme.colorScheme.onSurfaceVariant
                        },
                    )
                }
            }
        }
        Spacer(Modifier.height(MusikaSpacing.sm))
        when (current) {
            LibrarySection.Home -> HomeSection(
                repository = repository,
                storage = storage,
                playback = playback,
                playbackState = playbackState,
                onOpenAlbum = onOpenAlbum,
                onOpenArtist = onOpenArtist,
            )
            LibrarySection.Albums -> AlbumGrid(repository, onOpenAlbum, bigGrid)
            LibrarySection.Artists -> ArtistList(repository, onOpenArtist)
            LibrarySection.Songs -> SongList(repository, storage, playback, playbackState)
            LibrarySection.Playlists -> PlaylistList(repository, onOpenPlaylist)
        }
    }
}

@Composable
private fun AlbumGrid(
    repository: LibraryRepository,
    onOpen: (String) -> Unit,
    bigGrid: Boolean = false,
) {
    val pager = remember {
        Pager(PAGE) { repository.pagedAlbums() }
    }
    val albums = pager.flow.collectAsLazyPagingItems()
    if (albums.loadState.refresh is androidx.paging.LoadState.Loading && albums.itemCount == 0) {
        GridSkeleton()
        return
    }
    val gap = if (bigGrid) 2.dp else MusikaSpacing.lg
    LazyVerticalGrid(
        columns = GridCells.Fixed(if (bigGrid) 3 else 2),
        contentPadding = PaddingValues(
            start = if (bigGrid) 2.dp else MusikaSpacing.screen,
            end = if (bigGrid) 2.dp else MusikaSpacing.screen,
            top = if (bigGrid) 2.dp else MusikaSpacing.sm,
            bottom = MusikaSpacing.xxl,
        ),
        verticalArrangement = Arrangement.spacedBy(gap),
        horizontalArrangement = Arrangement.spacedBy(gap),
    ) {
        items(count = albums.itemCount) { index ->
            albums[index]?.let { album ->
                AlbumCard(
                    album = album,
                    onClick = { onOpen(album.id) },
                    showTitle = !bigGrid,
                )
            }
        }
    }
}

@Composable
private fun AlbumCard(
    album: AlbumEntity,
    onClick: () -> Unit,
    showTitle: Boolean = true,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClickLabel = album.album, onClick = onClick),
        verticalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
    ) {
        CoverArt(
            artPath = album.artPath,
            seed = album.id.hashCode(),
            modifier = Modifier
                .fillMaxWidth()
                .aspectRatio(1f),
            contentDescription = null,
        )
        if (showTitle) {
            Text(
                text = album.album,
                style = MaterialTheme.typography.titleMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = listOfNotNull(
                    album.albumArtist.takeIf { it.isNotBlank() },
                    album.year.takeIf { it > 0 }?.toString(),
                ).joinToString(" · "),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun ArtistList(
    repository: LibraryRepository,
    onOpen: (String) -> Unit,
) {
    val pager = remember { Pager(PAGE) { repository.pagedArtists() } }
    val artists = pager.flow.collectAsLazyPagingItems()
    if (artists.loadState.refresh is androidx.paging.LoadState.Loading && artists.itemCount == 0) {
        LoadingRows()
        return
    }
    LazyColumn(
        contentPadding = PaddingValues(
            horizontal = MusikaSpacing.screen,
            vertical = MusikaSpacing.sm,
        ),
        verticalArrangement = Arrangement.spacedBy(MusikaSpacing.xs),
    ) {
        items(count = artists.itemCount) { index ->
            artists[index]?.let { artist ->
                ArtistRow(artist = artist, onClick = { onOpen(artist.name) })
            }
        }
    }
}

@Composable
private fun ArtistRow(artist: ArtistEntity, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = MusikaSpacing.xxxl + 8.dp)
            .clickable(onClickLabel = artist.name, onClick = onClick)
            .padding(vertical = MusikaSpacing.sm),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
    ) {
        CoverArt(
            artPath = artist.artPath,
            seed = artist.name.hashCode(),
            modifier = Modifier.size(56.dp),
            shape = CircleShape,
        )
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = artist.name,
                style = MaterialTheme.typography.titleMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = "${artist.albumCount} albums · ${artist.trackCount} songs",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@Composable
private fun SongList(
    repository: LibraryRepository,
    storage: LibraryStorage,
    playback: PlaybackController,
    playbackState: PlaybackUiState,
) {
    val pager = remember { Pager(PAGE) { repository.pagedTracks() } }
    val songs = pager.flow.collectAsLazyPagingItems()
    if (songs.loadState.refresh is androidx.paging.LoadState.Loading && songs.itemCount == 0) {
        LoadingRows()
        return
    }
    val loaded = remember(songs.itemCount) {
        (0 until songs.itemCount).mapNotNull { songs[it] }
    }
    LazyColumn(
        contentPadding = PaddingValues(
            horizontal = MusikaSpacing.screen,
            vertical = MusikaSpacing.sm,
        ),
        verticalArrangement = Arrangement.spacedBy(MusikaSpacing.xs),
    ) {
        items(count = songs.itemCount) { index ->
            songs[index]?.let { track ->
                TrackRow(
                    title = track.title,
                    artist = track.artist,
                    durationLabel = formatDuration((track.duration * 1000).toLong()),
                    seed = track.hash.hashCode(),
                    artPath = track.artPath,
                    queueTrack = track.toPlaybackTrack(storage),
                    queueSource = track,
                    playing = playbackState.currentMediaId == track.hash,
                    onClick = {
                        playTracks(playback, storage, loaded.ifEmpty { listOf(track) }, track.hash)
                    },
                    onPlay = {
                        if (playbackState.currentMediaId == track.hash) {
                            playback.togglePlayPause()
                        } else {
                            playTracks(playback, storage, loaded.ifEmpty { listOf(track) }, track.hash)
                        }
                    },
                )
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PlaylistsScreen(
    repository: LibraryRepository,
    onOpenPlaylist: (Long) -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(modifier = modifier.fillMaxSize()) {
        TopAppBar(title = { Text("Playlists") })
        PlaylistList(repository, onOpenPlaylist)
    }
}

@Composable
private fun PlaylistList(
    repository: LibraryRepository,
    onOpen: (Long) -> Unit,
) {
    val pager = remember { Pager(PAGE) { repository.pagedPlaylists() } }
    val playlists = pager.flow.collectAsLazyPagingItems()
    LazyColumn(
        contentPadding = PaddingValues(
            horizontal = MusikaSpacing.screen,
            vertical = MusikaSpacing.sm,
        ),
        verticalArrangement = Arrangement.spacedBy(MusikaSpacing.xs),
    ) {
        items(count = playlists.itemCount) { index ->
            playlists[index]?.let { playlist ->
                PlaylistRow(
                    playlist = playlist,
                    onClick = { onOpen(playlist.id) },
                    repository = repository,
                )
            }
        }
    }
}

@Composable
fun PlaylistRow(
    playlist: PlaylistEntity,
    onClick: () -> Unit,
    repository: LibraryRepository? = null,
) {
    val cover by produceState<String?>(null, playlist.id, repository) {
        value = repository?.let { runCatching { it.playlistCover(playlist.id) }.getOrNull() }
    }
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClickLabel = playlist.name, onClick = onClick),
        shape = MaterialTheme.shapes.large,
        color = MaterialTheme.colorScheme.surfaceContainer,
    ) {
        Row(
            modifier = Modifier.padding(MusikaSpacing.md),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
        ) {
            if (cover != null) {
                CoverArt(
                    artPath = cover,
                    seed = playlist.id.hashCode(),
                    modifier = Modifier.size(56.dp),
                    shape = MaterialTheme.shapes.medium,
                    contentDescription = null,
                )
            } else {
                Surface(
                    shape = MaterialTheme.shapes.medium,
                    color = MaterialTheme.colorScheme.primaryContainer,
                ) {
                    Box(
                        modifier = Modifier.size(56.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = if (playlist.smart) {
                                Icons.Filled.AutoAwesome
                            } else {
                                Icons.AutoMirrored.Filled.QueueMusic
                            },
                            contentDescription = if (playlist.smart) "Smart playlist" else "Playlist",
                            tint = MaterialTheme.colorScheme.onPrimaryContainer,
                        )
                    }
                }
            }
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = playlist.name,
                    style = MaterialTheme.typography.titleMedium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = if (playlist.smart) "Smart snapshot" else "Playlist",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

@Composable
private fun GridSkeleton() {
    LazyVerticalGrid(
        columns = GridCells.Fixed(2),
        contentPadding = PaddingValues(MusikaSpacing.screen),
        verticalArrangement = Arrangement.spacedBy(MusikaSpacing.lg),
        horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.lg),
    ) {
        items(6) {
            Column(verticalArrangement = Arrangement.spacedBy(MusikaSpacing.sm)) {
                ShimmerBox(
                    modifier = Modifier
                        .fillMaxWidth()
                        .aspectRatio(1f),
                )
                ShimmerBox(
                    modifier = Modifier
                        .fillMaxWidth(0.7f)
                        .height(16.dp),
                )
            }
        }
    }
}
