package io.github.musika.mobile.design.components

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.design.MusikaSizes
import io.github.musika.mobile.design.MusikaSpacing

/**
 * Playlist row with a 2x2 artwork mosaic. A smart playlist carries a visible
 * "Smart" pill and the supporting line says "snapshot", so the state is never
 * indicated by colour alone.
 */
@Composable
fun PlaylistRow(
    name: String,
    trackCount: Int,
    seeds: List<Int>,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    smart: Boolean = false,
) {
    Row(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = 72.dp)
            .clip(MaterialTheme.shapes.medium)
            .clickable(onClickLabel = name, onClick = onClick)
            .padding(horizontal = MusikaSpacing.sm, vertical = MusikaSpacing.sm),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
    ) {
        PlaylistMosaic(seeds = seeds, modifier = Modifier.size(MusikaSizes.artworkMedium))
        Column(
            modifier = Modifier
                .weight(1f)
                .semantics(mergeDescendants = true) {},
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = name,
                    style = MaterialTheme.typography.titleMedium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f, fill = false),
                )
                if (smart) {
                    Spacer(modifier = Modifier.width(MusikaSpacing.sm))
                    SmartBadge()
                }
            }
            Text(
                text = if (smart) {
                    "$trackCount songs · snapshot"
                } else {
                    "$trackCount songs · synced"
                },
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
private fun SmartBadge() {
    Surface(
        shape = CircleShape,
        color = MaterialTheme.colorScheme.secondaryContainer,
        contentColor = MaterialTheme.colorScheme.onSecondaryContainer,
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Icon(
                imageVector = Icons.Filled.AutoAwesome,
                contentDescription = null,
                modifier = Modifier.size(12.dp),
            )
            Text(text = "Smart", style = MaterialTheme.typography.labelSmall)
        }
    }
}

/** Four generated covers in a 2x2 grid, clipped to the medium shape. */
@Composable
fun PlaylistMosaic(
    seeds: List<Int>,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier
            .clip(MaterialTheme.shapes.medium)
            .background(MaterialTheme.colorScheme.surfaceContainerHigh),
    ) {
        Row(modifier = Modifier.weight(1f)) {
            MosaicCell(seeds.getOrElse(0) { 0 }, Modifier.weight(1f).fillMaxHeight())
            MosaicCell(seeds.getOrElse(1) { 1 }, Modifier.weight(1f).fillMaxHeight())
        }
        Row(modifier = Modifier.weight(1f)) {
            MosaicCell(seeds.getOrElse(2) { 2 }, Modifier.weight(1f).fillMaxHeight())
            MosaicCell(seeds.getOrElse(3) { 3 }, Modifier.weight(1f).fillMaxHeight())
        }
    }
}

@Composable
private fun MosaicCell(seed: Int, modifier: Modifier) {
    Box(modifier = modifier.background(artworkBrush(seed)))
}
