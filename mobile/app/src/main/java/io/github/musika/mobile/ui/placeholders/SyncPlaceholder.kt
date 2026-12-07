package io.github.musika.mobile.ui.placeholders

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Sync
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.PhoneAndroid
import androidx.compose.material.icons.outlined.Wifi
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.design.MusikaSizes
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.design.components.MusikaToolbar
import io.github.musika.mobile.design.components.SectionHeader
import io.github.musika.mobile.design.rememberMusikaHaptics
import kotlinx.coroutines.delay

private enum class SyncUiState { Idle, Syncing, Complete }

/**
 * Sync placeholder: paired-device card, storage, simulated progress and the
 * automatic-sync switch. All state is local; no HTTP client and no service.
 *
 * TODO(T4.1/T4.2): replace the simulated run with `SyncService` progress and
 * the real paired device from the encrypted store.
 */
@Composable
fun SyncPlaceholder(modifier: Modifier = Modifier) {
    val device = DummyLibrary.device
    var stateName by rememberSaveable { mutableStateOf(SyncUiState.Idle.name) }
    val state = SyncUiState.valueOf(stateName)
    var progress by rememberSaveable { mutableFloatStateOf(0f) }
    var autoSync by rememberSaveable { mutableStateOf(true) }
    val haptics = rememberMusikaHaptics()

    LaunchedEffect(stateName) {
        if (state == SyncUiState.Syncing) {
            progress = 0f
            while (progress < 1f) {
                delay(110)
                progress = (progress + 0.025f).coerceAtMost(1f)
            }
            stateName = SyncUiState.Complete.name
        }
    }

    Column(modifier = modifier.fillMaxSize()) {
        MusikaToolbar(
            title = "Sync",
            subtitle = "Wi-Fi only · nothing leaves your network",
        )
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(
                    start = MusikaSpacing.screen,
                    end = MusikaSpacing.screen,
                    bottom = MusikaSpacing.xxl,
                ),
            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.lg),
        ) {
            DeviceCard(
                name = device.name,
                connected = device.connected,
                usedBytes = device.usedBytes,
                totalBytes = device.totalBytes,
                lastSync = if (state == SyncUiState.Complete) "Just now" else device.lastSync,
                songs = device.syncedSongs,
                playlists = device.syncedPlaylists,
            )

            when (state) {
                SyncUiState.Idle -> Button(
                    onClick = {
                        stateName = SyncUiState.Syncing.name
                        haptics.syncStart()
                    },
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 52.dp),
                ) {
                    Icon(
                        imageVector = Icons.Filled.Sync,
                        contentDescription = null,
                        modifier = Modifier.size(20.dp),
                    )
                    Spacer(modifier = Modifier.size(MusikaSpacing.sm))
                    Text(text = "Sync now")
                }

                SyncUiState.Syncing -> SyncProgress(
                    progress = progress,
                    onCancel = {
                        stateName = SyncUiState.Idle.name
                        progress = 0f
                    },
                )

                SyncUiState.Complete -> Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(MaterialTheme.shapes.large)
                        .background(MaterialTheme.colorScheme.primaryContainer)
                        .padding(MusikaSpacing.lg),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
                ) {
                    Icon(
                        imageVector = Icons.Filled.CheckCircle,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.onPrimaryContainer,
                    )
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = "Up to date",
                            style = MaterialTheme.typography.titleMedium,
                            color = MaterialTheme.colorScheme.onPrimaryContainer,
                        )
                        Text(
                            text = "Every selected song is on this phone.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onPrimaryContainer,
                        )
                    }
                    OutlinedButton(onClick = { stateName = SyncUiState.Idle.name }) {
                        Text(text = "Again")
                    }
                }
            }

            SectionHeader(
                title = "Options",
                supportingText = "Applies to ${device.name}",
            )

            OptionRow(
                title = "Sync automatically",
                detail = "When this phone joins the same Wi-Fi network",
                checked = autoSync,
                onCheckedChange = { autoSync = it },
            )
            OptionRow(
                title = "Include lyrics and artwork",
                detail = "Adds a little storage; covers stay in the app cache",
                checked = true,
                onCheckedChange = { /* TODO(T4.2): persisted sync preference */ },
            )

            Row(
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
                    text = "Removing a phone or a selection never deletes anything " +
                        "from the desktop library.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

@Composable
private fun DeviceCard(
    name: String,
    connected: Boolean,
    usedBytes: Long,
    totalBytes: Long,
    lastSync: String,
    songs: Int,
    playlists: Int,
) {
    val usedFraction = if (totalBytes > 0) usedBytes.toFloat() / totalBytes.toFloat() else 0f
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.extraLarge,
        color = MaterialTheme.colorScheme.surfaceContainerHigh,
    ) {
        Column(
            modifier = Modifier.padding(MusikaSpacing.lg),
            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
            ) {
                Box(
                    modifier = Modifier
                        .size(52.dp)
                        .background(MaterialTheme.colorScheme.primaryContainer, CircleShape),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.Outlined.PhoneAndroid,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.onPrimaryContainer,
                    )
                }
                Column(modifier = Modifier.weight(1f)) {
                    Text(text = name, style = MaterialTheme.typography.titleLarge)
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.Wifi,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(16.dp),
                        )
                        Text(
                            text = if (connected) "Connected · last sync $lastSync" else "Offline · last sync $lastSync",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            }

            LinearProgressIndicator(
                progress = { usedFraction },
                modifier = Modifier
                    .fillMaxWidth()
                    .height(8.dp)
                    .clip(CircleShape),
                color = MaterialTheme.colorScheme.primary,
                trackColor = MaterialTheme.colorScheme.surfaceContainerHighest,
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = "${usedBytes.toGigabytes()} of ${totalBytes.toGigabytes()} used",
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Text(
                    text = "${(totalBytes - usedBytes).toGigabytes()} free",
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            Text(
                text = "%,d songs · %d playlists on this phone".format(songs, playlists),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@Composable
private fun SyncProgress(progress: Float, onCancel: () -> Unit) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.large,
        color = MaterialTheme.colorScheme.surfaceContainer,
    ) {
        Column(
            modifier = Modifier.padding(MusikaSpacing.lg),
            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
        ) {
            Text(text = "Syncing your library", style = MaterialTheme.typography.titleMedium)
            LinearProgressIndicator(
                progress = { progress },
                modifier = Modifier
                    .fillMaxWidth()
                    .height(8.dp)
                    .clip(CircleShape),
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "${(progress * 100).toInt()}% · 312 of 1,248 files",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                TextButton(onClick = onCancel) {
                    Text(text = "Cancel")
                }
            }
            Text(
                text = "Night Ferry — Owen Rook.flac",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                textAlign = TextAlign.Start,
            )
        }
    }
}

@Composable
private fun OptionRow(
    title: String,
    detail: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = MusikaSizes.minTouchTarget)
            .clip(MaterialTheme.shapes.medium)
            .padding(vertical = MusikaSpacing.xs),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(text = title, style = MaterialTheme.typography.titleSmall)
            Text(
                text = detail,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        Switch(checked = checked, onCheckedChange = onCheckedChange)
    }
}
