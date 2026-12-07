package io.github.musika.mobile.ui.library

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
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
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Surface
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
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.data.AlbumEntity
import io.github.musika.mobile.data.ArtistEntity
import io.github.musika.mobile.data.LibraryRepository
import io.github.musika.mobile.data.LibraryStorage
import io.github.musika.mobile.data.PlaylistEntity
import io.github.musika.mobile.data.TrackEntity
import io.github.musika.mobile.design.ArtBackdrop
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.rememberArtColors
import io.github.musika.mobile.design.components.TrackRow
import io.github.musika.mobile.playback.PlaybackController
import io.github.musika.mobile.playback.PlaybackUiState
import io.github.musika.mobile.ui.components.CoverArt
import io.github.musika.mobile.ui.components.formatDuration
import io.github.musika.mobile.ui.components.playTracks
import io.github.musika.mobile.ui.components.toPlaybackTrack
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
    val colors = rememberArtColors(artPath)
    val scope = rememberCoroutineScope()

    ArtBackdrop(artPath = artPath, topAlpha = if (circle) 0.0f else 0.5f) {
        LazyColumn(
            modifier = modifier.fillMaxSize(),
            contentPadding = PaddingValues(bottom = MusikaSpacing.xxl),
        ) {
            item {
                if (circle) {
                    ArtistHeader(
                        title = title,
                        subtitle = subtitle,
                        artPath = artPath,
                        seed = seed,
                        onBack = onBack,
                        favorite = favorite,
                        onFavorite = onFavorite,
                    )
                } else {
                    RecordHeader(
                        title = title,
                        subtitle = subtitle,
                        artPath = artPath,
                        seed = seed,
                        onBack = onBack,
                    )
                }
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(
                            horizontal = MusikaSpacing.screen,
                            vertical = MusikaSpacing.lg,
                        ),
                    horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    // The one accent surface on the page: start playing.
                    Surface(
                        shape = CircleShape,
                        color = colors.accent,
                        modifier = Modifier.clickable(
                            enabled = tracks.isNotEmpty(),
                        ) {
                            playback.setShuffle(false)
                            playTracks(playback, storage, tracks)
                        },
                    ) {
                        Row(
                            modifier = Modifier.padding(
                                horizontal = MusikaSpacing.xl,
                                vertical = MusikaSpacing.md,
                            ),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
                        ) {
                            Icon(
                                Icons.Filled.PlayArrow,
                                contentDescription = null,
                                tint = colors.onAccent,
                            )
                            Text(
                                "Play",
                                color = colors.onAccent,
                                style = MaterialTheme.typography.titleSmall,
                            )
                        }
                    }
                    OutlinedButton(
                        onClick = {
                            playback.setShuffle(true)
                            playTracks(playback, storage, tracks)
                        },
                        enabled = tracks.isNotEmpty(),
                        colors = ButtonDefaults.outlinedButtonColors(
                            contentColor = MaterialTheme.colorScheme.onSurface,
                        ),
                    ) {
                        Icon(
                            Icons.Filled.Shuffle,
                            contentDescription = null,
                            modifier = Modifier.size(18.dp),
                        )
                        Spacer(Modifier.size(MusikaSpacing.xs))
                        Text("Shuffle")
                    }
                }
            }

            items(tracks.size, key = { tracks[it].hash }) { index ->
                val track = tracks[index]
                TrackRow(
                    title = track.title,
                    artist = track.artist,
                    durationLabel = formatDuration((track.duration * 1000).toLong()),
                    seed = track.hash.hashCode(),
                    artPath = track.artPath,
                    queueTrack = track.toPlaybackTrack(storage),
                    queueSource = track,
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

/**
 * An artist page opens on their face: the portrait runs full width behind the
 * name, scrimmed into the page so the text stays readable. No cover tile, no
 * circular crop, because the portrait is the point.
 */
@Composable
private fun ArtistHeader(
    title: String,
    subtitle: String,
    artPath: String?,
    seed: Int,
    onBack: () -> Unit,
    favorite: Boolean,
    onFavorite: (() -> Unit)?,
) {
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .height(360.dp),
    ) {
        CoverArt(
            artPath = artPath,
            seed = seed,
            modifier = Modifier.fillMaxSize(),
            shape = RoundedCornerShape(bottomStart = 24.dp, bottomEnd = 24.dp),
            contentDescription = null,
        )
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(
                    Brush.verticalGradient(
                        0.0f to Color(0x44000000),
                        0.45f to Color(0x77000000),
                        1.0f to MaterialTheme.colorScheme.background,
                    ),
                ),
        )
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .windowInsetsPadding(WindowInsets.statusBars)
                .padding(horizontal = MusikaSpacing.xs),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onBack) {
                Icon(
                    Icons.AutoMirrored.Filled.ArrowBack,
                    contentDescription = "Back",
                    tint = Color.White,
                )
            }
            Spacer(Modifier.weight(1f))
            if (onFavorite != null) {
                IconButton(onClick = onFavorite) {
                    Icon(
                        imageVector = if (favorite) {
                            Icons.Filled.Favorite
                        } else {
                            Icons.Filled.FavoriteBorder
                        },
                        contentDescription = if (favorite) {
                            "Remove from favourites"
                        } else {
                            "Add to favourites"
                        },
                        tint = Color.White,
                    )
                }
            }
        }
        Column(
            modifier = Modifier
                .align(Alignment.BottomStart)
                .fillMaxWidth()
                .padding(horizontal = MusikaSpacing.screen),
            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.xs),
        ) {
            Text(
                text = title,
                style = MaterialTheme.typography.displaySmall.copy(
                    fontWeight = FontWeight.Bold,
                ),
                color = Color.White,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
            if (subtitle.isNotBlank()) {
                Text(
                    text = subtitle,
                    style = MaterialTheme.typography.bodyMedium,
                    color = Color.White.copy(alpha = 0.8f),
                )
            }
            Spacer(Modifier.height(MusikaSpacing.md))
        }
    }
}

@Composable
private fun RecordHeader(
    title: String,
    subtitle: String,
    artPath: String?,
    seed: Int,
    onBack: () -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .windowInsetsPadding(WindowInsets.statusBars)
            .padding(horizontal = MusikaSpacing.screen),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onBack, modifier = Modifier.offset(x = (-8).dp)) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back")
            }
        }
        Spacer(Modifier.height(MusikaSpacing.sm))
        CoverArt(
            artPath = artPath,
            seed = seed,
            modifier = Modifier
                .align(Alignment.CenterHorizontally)
                .size(216.dp),
            shape = MaterialTheme.shapes.large,
            contentDescription = null,
        )
        Spacer(Modifier.height(MusikaSpacing.lg))
        Text(
            text = title,
            style = MaterialTheme.typography.headlineMedium.copy(fontWeight = FontWeight.Bold),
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
    }
}
