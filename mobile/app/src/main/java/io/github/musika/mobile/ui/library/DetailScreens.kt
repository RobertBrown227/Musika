package io.github.musika.mobile.ui.library

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Shuffle
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.data.AlbumEntity
import io.github.musika.mobile.data.ArtistEntity
import io.github.musika.mobile.data.LibraryRepository
import io.github.musika.mobile.data.LibraryStorage
import io.github.musika.mobile.data.PlaylistEntity
import io.github.musika.mobile.data.TrackEntity
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.components.TrackRow
import io.github.musika.mobile.playback.PlaybackController
import io.github.musika.mobile.playback.PlaybackUiState
import io.github.musika.mobile.ui.components.CoverArt
import io.github.musika.mobile.ui.components.formatDuration
import io.github.musika.mobile.ui.components.playTracks
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AlbumDetailScreen(
    albumId: String,
    repository: LibraryRepository,
    storage: LibraryStorage,
    playback: PlaybackController,
    playbackState: PlaybackUiState,
    onBack: () -> Unit,
    modifier: Modifier = Modifier,
) {
    var album by remember(albumId) { mutableStateOf<AlbumEntity?>(null) }
    var tracks by remember(albumId) { mutableStateOf<List<TrackEntity>>(emptyList()) }
    LaunchedEffect(albumId) {
        album = repository.album(albumId)
        tracks = repository.albumTracks(albumId)
    }
    DetailScaffold(
        title = album?.album ?: "Album",
        subtitle = listOfNotNull(
            album?.albumArtist?.takeIf { it.isNotBlank() },
            album?.year?.takeIf { it > 0 }?.toString(),
            "${tracks.size} songs",
        ).joinToString(" · "),
        artPath = album?.artPath,
        seed = albumId.hashCode(),
        onBack = onBack,
        tracks = tracks,
        storage = storage,
        playback = playback,
        playbackState = playbackState,
        modifier = modifier,
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ArtistDetailScreen(
    artistName: String,
    repository: LibraryRepository,
    storage: LibraryStorage,
    playback: PlaybackController,
    playbackState: PlaybackUiState,
    onBack: () -> Unit,
    modifier: Modifier = Modifier,
) {
    var artist by remember(artistName) { mutableStateOf<ArtistEntity?>(null) }
    var tracks by remember(artistName) { mutableStateOf<List<TrackEntity>>(emptyList()) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(artistName) {
        artist = repository.artist(artistName)
        tracks = repository.artistTracks(artistName)
    }
    DetailScaffold(
        title = artistName,
        subtitle = artist?.let { "${it.albumCount} albums · ${it.trackCount} songs" } ?: "",
        artPath = artist?.artPath,
        seed = artistName.hashCode(),
        circle = true,
        onBack = onBack,
        tracks = tracks,
        storage = storage,
        playback = playback,
        playbackState = playbackState,
        favorite = artist?.favorite ?: false,
        onFavorite = {
            val next = !(artist?.favorite ?: false)
            scope.launch {
                repository.setArtistFavorite(artistName, next)
                artist = repository.artist(artistName)
            }
        },
        modifier = modifier,
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PlaylistDetailScreen(
    playlistId: Long,
    repository: LibraryRepository,
    storage: LibraryStorage,
    playback: PlaybackController,
    playbackState: PlaybackUiState,
    onBack: () -> Unit,
    modifier: Modifier = Modifier,
) {
    var playlist by remember(playlistId) { mutableStateOf<PlaylistEntity?>(null) }
    var tracks by remember(playlistId) { mutableStateOf<List<TrackEntity>>(emptyList()) }
    LaunchedEffect(playlistId) {
        playlist = repository.playlist(playlistId)
        tracks = repository.playlistTracks(playlistId)
    }
    DetailScaffold(
        title = playlist?.name ?: "Playlist",
        subtitle = playlist?.let {
            if (it.smart) "Smart snapshot · ${tracks.size} songs" else "${tracks.size} songs"
        } ?: "",
        artPath = tracks.firstOrNull()?.artPath,
        seed = playlistId.hashCode(),
        onBack = onBack,
        tracks = tracks,
        storage = storage,
        playback = playback,
        playbackState = playbackState,
        modifier = modifier,
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DetailScaffold(
    title: String,
    subtitle: String,
    artPath: String?,
    seed: Int,
    onBack: () -> Unit,
    tracks: List<TrackEntity>,
    storage: LibraryStorage,
    playback: PlaybackController,
    playbackState: PlaybackUiState,
    modifier: Modifier = Modifier,
    circle: Boolean = false,
    favorite: Boolean = false,
    onFavorite: (() -> Unit)? = null,
) {
    Column(modifier = modifier.fillMaxSize()) {
        TopAppBar(
            title = { Text(title, maxLines = 1, overflow = TextOverflow.Ellipsis) },
            navigationIcon = {
                IconButton(onClick = onBack) {
                    Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back")
                }
            },
            actions = {
                if (onFavorite != null) {
                    IconButton(onClick = onFavorite) {
                        Icon(
                            imageVector = if (favorite) Icons.Filled.Favorite else Icons.Filled.FavoriteBorder,
                            contentDescription = if (favorite) "Remove from favourites" else "Add to favourites",
                        )
                    }
                }
            },
        )
        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(bottom = MusikaSpacing.xxl),
        ) {
            item {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = MusikaSpacing.screen),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    CoverArt(
                        artPath = artPath,
                        seed = seed,
                        modifier = Modifier.size(200.dp),
                        shape = if (circle) CircleShape else MaterialTheme.shapes.extraLarge,
                    )
                    Spacer(Modifier.height(MusikaSpacing.md))
                    Text(
                        text = title,
                        style = MaterialTheme.typography.headlineSmall,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    if (subtitle.isNotBlank()) {
                        Text(
                            text = subtitle,
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Spacer(Modifier.height(MusikaSpacing.md))
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Button(
                            onClick = {
                                playback.setShuffle(false)
                                playTracks(playback, storage, tracks)
                            },
                            enabled = tracks.isNotEmpty(),
                        ) {
                            Icon(Icons.Filled.PlayArrow, contentDescription = null)
                            Spacer(Modifier.size(MusikaSpacing.xs))
                            Text("Play")
                        }
                        FilledTonalButton(
                            onClick = {
                                playback.setShuffle(true)
                                playTracks(playback, storage, tracks)
                            },
                            enabled = tracks.isNotEmpty(),
                        ) {
                            Icon(Icons.Filled.Shuffle, contentDescription = null)
                            Spacer(Modifier.size(MusikaSpacing.xs))
                            Text("Shuffle")
                        }
                    }
                    Spacer(Modifier.height(MusikaSpacing.lg))
                }
            }
            items(tracks, key = { it.hash }) { track ->
                TrackRow(
                    title = track.title,
                    artist = track.artist,
                    durationLabel = formatDuration((track.duration * 1000).toLong()),
                    seed = track.hash.hashCode(),
                    playing = playbackState.currentMediaId == track.hash,
                    modifier = Modifier.padding(horizontal = MusikaSpacing.md),
                    onClick = { playTracks(playback, storage, tracks, track.hash) },
                    onPlay = {
                        if (playbackState.currentMediaId == track.hash) {
                            playback.togglePlayPause()
                        } else {
                            playTracks(playback, storage, tracks, track.hash)
                        }
                    },
                )
            }
            if (tracks.isEmpty()) {
                item {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(MusikaSpacing.xxl),
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            "No songs here yet",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            }
        }
    }
}
