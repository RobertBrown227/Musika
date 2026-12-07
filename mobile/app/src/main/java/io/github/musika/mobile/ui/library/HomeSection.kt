package io.github.musika.mobile.ui.library

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.data.AlbumEntity
import io.github.musika.mobile.data.ArtistEntity
import io.github.musika.mobile.data.LibraryRepository
import io.github.musika.mobile.data.LibraryStorage
import io.github.musika.mobile.data.TrackEntity
import io.github.musika.mobile.design.MusikaSizes
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.components.LoadingRows
import io.github.musika.mobile.design.rememberArtColors
import io.github.musika.mobile.design.rememberPressScale
import io.github.musika.mobile.playback.PlaybackController
import io.github.musika.mobile.playback.PlaybackUiState
import io.github.musika.mobile.ui.components.CoverArt
import io.github.musika.mobile.ui.components.playTracks

/**
 * Library home.
 *
 * The last record listened to gets the space; below it, real shelves built from
 * Room only: artists the desktop sent portraits for, and albums in the order
 * their music arrived. Nothing here is recommended or autoplayed, and nothing is
 * invented: an empty library shows the empty state instead of shelves.
 */
@Composable
fun HomeSection(
    repository: LibraryRepository,
    storage: LibraryStorage,
    playback: PlaybackController,
    playbackState: PlaybackUiState,
    onOpenAlbum: (String) -> Unit,
    onOpenArtist: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    var recent by remember { mutableStateOf<List<TrackEntity>>(emptyList()) }
    var artists by remember { mutableStateOf<List<ArtistEntity>>(emptyList()) }
    var albums by remember { mutableStateOf<List<AlbumEntity>>(emptyList()) }
    var total by remember { mutableIntStateOf(0) }
    var loading by remember { mutableStateOf(true) }
    var firstTrack by remember { mutableStateOf<TrackEntity?>(null) }

    LaunchedEffect(Unit) {
        loading = true
        recent = runCatching { repository.recentlyPlayed(8) }.getOrDefault(emptyList())
        artists = runCatching { repository.artistsWithArt(12) }.getOrDefault(emptyList())
        albums = runCatching { repository.recentlyAddedAlbums(12) }.getOrDefault(emptyList())
        total = runCatching { repository.trackCount() }.getOrDefault(0)
        firstTrack = albums.firstOrNull()?.let { album ->
            runCatching { repository.albumTracks(album.id).firstOrNull() }.getOrNull()
        }
        loading = false
    }

    when {
        loading -> LoadingRows(modifier = modifier)
        total == 0 -> EmptyLibrary(modifier = modifier)
        else -> LazyColumn(
            modifier = modifier.fillMaxSize(),
            contentPadding = PaddingValues(bottom = MusikaSpacing.xxl),
            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.section),
        ) {
            item {
                Column(
                    modifier = Modifier.padding(
                        start = MusikaSpacing.screen,
                        end = MusikaSpacing.screen,
                        top = MusikaSpacing.xl,
                    ),
                ) {
                    Text(
                        text = "Your library",
                        style = MaterialTheme.typography.headlineMedium.copy(
                            fontWeight = FontWeight.Bold,
                        ),
                    )
                    Text(
                        text = "$total songs on this phone",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }

            // No play history yet on a fresh install, so the newest record is the
            // honest thing to put here rather than an empty slot.
            val hero = recent.firstOrNull() ?: firstTrack
            if (hero != null) {
                item {
                    HeroCard(
                        track = hero,
                        playing = playbackState.currentMediaId == hero.hash,
                        fromHistory = recent.isNotEmpty(),
                        onOpenAlbum = { onOpenAlbum(hero.album) },
                        onPlay = {
                            if (playbackState.currentMediaId == hero.hash) {
                                playback.togglePlayPause()
                            } else {
                                playTracks(playback, storage, listOf(hero), hero.hash)
                            }
                        },
                    )
                }
            }

            if (artists.isNotEmpty()) {
                item {
                    Column(verticalArrangement = Arrangement.spacedBy(MusikaSpacing.header)) {
                        ShelfTitle("Your artists")
                        LazyRow(
                            contentPadding = PaddingValues(horizontal = MusikaSpacing.screen),
                            horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.lg),
                        ) {
                            items(artists, key = { it.name }) { artist ->
                                ArtistBubble(artist = artist) { onOpenArtist(artist.name) }
                            }
                        }
                    }
                }
            }

            if (albums.isNotEmpty()) {
                item {
                    Column(verticalArrangement = Arrangement.spacedBy(MusikaSpacing.header)) {
                        ShelfTitle("Recently added")
                        LazyRow(
                            contentPadding = PaddingValues(horizontal = MusikaSpacing.screen),
                            horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.lg),
                        ) {
                            items(albums, key = { it.id }) { album ->
                                AlbumTile(album = album) { onOpenAlbum(album.id) }
                            }
                        }
                    }
                }
            }

            if (recent.size > 1) {
                item {
                    Column(verticalArrangement = Arrangement.spacedBy(MusikaSpacing.header)) {
                        ShelfTitle("On repeat")
                        LazyRow(
                            contentPadding = PaddingValues(horizontal = MusikaSpacing.screen),
                            horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
                        ) {
                            items(recent.drop(1), key = { it.hash }) { track ->
                                RecentTile(
                                    track = track,
                                    playing = playbackState.currentMediaId == track.hash,
                                    onPlay = {
                                        playTracks(playback, storage, recent, track.hash)
                                    },
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun ShelfTitle(text: String) {
    Text(
        text = text,
        style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.Bold),
        modifier = Modifier.padding(horizontal = MusikaSpacing.screen),
    )
}

/**
 * The record in progress. Its cover supplies the panel's own tint, which is why
 * this is the one place a gradient sits on a card rather than the page.
 */
@Composable
private fun HeroCard(
    track: TrackEntity,
    playing: Boolean,
    fromHistory: Boolean,
    onPlay: () -> Unit,
    onOpenAlbum: () -> Unit,
) {
    val colors = rememberArtColors(track.artPath)
    val (interaction, scale) = rememberPressScale()
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = MusikaSpacing.screen)
            .height(196.dp)
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
            }
            .clip(MaterialTheme.shapes.large)
            .clickable(
                interactionSource = interaction,
                indication = androidx.compose.foundation.LocalIndication.current,
                onClickLabel = "Open album",
                onClick = onOpenAlbum,
            ),
    ) {
        CoverArt(
            artPath = track.artPath,
            seed = track.hash.hashCode(),
            modifier = Modifier.fillMaxSize(),
            shape = MaterialTheme.shapes.large,
            contentDescription = null,
        )
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(
                    Brush.verticalGradient(
                        0.0f to Color.Transparent,
                        0.55f to Color(0x66000000),
                        1.0f to Color(0xCC000000),
                    ),
                ),
        )
        Row(
            modifier = Modifier
                .align(Alignment.BottomStart)
                .fillMaxWidth()
                .padding(MusikaSpacing.lg),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = when {
                        playing -> "Playing now"
                        fromHistory -> "Pick up where you left off"
                        else -> "Start here"
                    },
                    style = MaterialTheme.typography.labelSmall,
                    color = Color.White.copy(alpha = 0.75f),
                )
                Text(
                    text = track.title,
                    style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.Bold),
                    color = Color.White,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = track.artist,
                    style = MaterialTheme.typography.bodyMedium,
                    color = Color.White.copy(alpha = 0.78f),
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            Surface(
                shape = CircleShape,
                color = colors.accent,
                modifier = Modifier
                    .size(56.dp)
                    .clickable(onClickLabel = if (playing) "Pause" else "Play", onClick = onPlay),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = if (playing) Icons.Filled.Pause else Icons.Filled.PlayArrow,
                        contentDescription = if (playing) "Pause" else "Play",
                        tint = colors.onAccent,
                        modifier = Modifier.size(30.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun ArtistBubble(artist: ArtistEntity, onClick: () -> Unit) {
    val (interaction, scale) = rememberPressScale(0.94f)
    Column(
        modifier = Modifier
            .width(112.dp)
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
            }
            .clickable(
                interactionSource = interaction,
                indication = androidx.compose.foundation.LocalIndication.current,
                onClickLabel = artist.name,
                onClick = onClick,
            ),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
    ) {
        CoverArt(
            artPath = artist.artPath,
            seed = artist.name.hashCode(),
            modifier = Modifier.size(96.dp),
            shape = CircleShape,
            contentDescription = null,
        )
        Text(
            text = artist.name,
            style = MaterialTheme.typography.labelLarge,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun AlbumTile(album: AlbumEntity, onClick: () -> Unit) {
    val (interaction, scale) = rememberPressScale(0.95f)
    Column(
        modifier = Modifier
            .width(148.dp)
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
            }
            .clickable(
                interactionSource = interaction,
                indication = androidx.compose.foundation.LocalIndication.current,
                onClickLabel = album.album,
                onClick = onClick,
            ),
        verticalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
    ) {
        CoverArt(
            artPath = album.artPath,
            seed = album.id.hashCode(),
            modifier = Modifier.size(148.dp),
            shape = MaterialTheme.shapes.medium,
            contentDescription = null,
        )
        Text(
            text = album.album,
            style = MaterialTheme.typography.titleSmall,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Text(
            text = album.albumArtist,
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun RecentTile(track: TrackEntity, playing: Boolean, onPlay: () -> Unit) {
    Column(
        modifier = Modifier
            .width(128.dp)
            .clickable(onClickLabel = track.title, onClick = onPlay),
        verticalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
    ) {
        CoverArt(
            artPath = track.artPath,
            seed = track.hash.hashCode(),
            modifier = Modifier.size(128.dp),
            shape = MaterialTheme.shapes.medium,
            contentDescription = null,
        )
        Text(
            text = track.title,
            style = MaterialTheme.typography.bodyMedium,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Text(
            text = if (playing) "Playing" else track.artist,
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun EmptyLibrary(modifier: Modifier = Modifier) {
    Column(
        modifier = modifier
            .fillMaxSize()
            .padding(MusikaSpacing.screen),
        verticalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
    ) {
        Spacer(Modifier.height(MusikaSpacing.section))
        Text(
            text = "Nothing here yet",
            style = MaterialTheme.typography.headlineSmall.copy(fontWeight = FontWeight.Bold),
        )
        Text(
            text = "Open the Sync tab on your phone and pair with Musika on your computer. " +
                "The music you pick there lands in this library.",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}
