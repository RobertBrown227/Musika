package io.github.musika.mobile.design.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.grid.itemsIndexed
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.musika.mobile.design.MusikaSizes
import io.github.musika.mobile.design.MusikaSpacing

/**
 * Scaffold for a paged artwork grid.
 *
 * This ticket renders in-memory lists. T3.5 swaps the `List<T>` for a
 * `LazyPagingItems<T>` overload (Paging 3 is already on the classpath); the
 * loading, empty and gap behaviour stays here so every grid looks the same.
 */
@Composable
fun <T> MusikaPagedGrid(
    items: List<T>,
    modifier: Modifier = Modifier,
    columns: Int = 2,
    loading: Boolean = false,
    skeletonCount: Int = 6,
    contentPadding: PaddingValues = PaddingValues(
        start = MusikaSpacing.screen,
        end = MusikaSpacing.screen,
        top = MusikaSpacing.sm,
        bottom = MusikaSpacing.xxl,
    ),
    key: ((T) -> Any)? = null,
    emptyContent: @Composable () -> Unit = {},
    itemContent: @Composable (T) -> Unit,
) {
    when {
        loading -> LazyVerticalGrid(
            columns = GridCells.Fixed(columns),
            modifier = modifier.fillMaxSize(),
            contentPadding = contentPadding,
            verticalArrangement = Arrangement.spacedBy(MusikaSizes.gridGap),
            horizontalArrangement = Arrangement.spacedBy(MusikaSizes.gridGap),
        ) {
            items(skeletonCount) { index ->
                ShimmerBox(
                    modifier = Modifier
                        .fillMaxWidth()
                        .aspectRatio(if (index % 3 == 0) 1.18f else 0.82f),
                    shape = MaterialTheme.shapes.large,
                )
            }
        }

        items.isEmpty() -> Box(
            modifier = modifier
                .fillMaxSize()
                .padding(horizontal = MusikaSpacing.lg),
            contentAlignment = Alignment.Center,
        ) {
            emptyContent()
        }

        else -> LazyVerticalGrid(
            columns = GridCells.Fixed(columns),
            modifier = modifier.fillMaxSize(),
            contentPadding = contentPadding,
            verticalArrangement = Arrangement.spacedBy(MusikaSizes.gridGap),
            horizontalArrangement = Arrangement.spacedBy(MusikaSizes.gridGap),
        ) {
            if (key != null) {
                items(items, key = key) { item -> itemContent(item) }
            } else {
                itemsIndexed(items) { _, item -> itemContent(item) }
            }
        }
    }
}

/** Skeleton list for song/playlist screens. */
@Composable
fun LoadingRows(
    modifier: Modifier = Modifier,
    rows: Int = 8,
    contentPadding: PaddingValues = PaddingValues(
        horizontal = MusikaSpacing.screen,
        vertical = MusikaSpacing.sm,
    ),
) {
    LazyColumn(
        modifier = modifier.fillMaxSize(),
        contentPadding = contentPadding,
        verticalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
    ) {
        items(rows) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
            ) {
                ShimmerBox(
                    modifier = Modifier
                        .fillMaxWidth(0.13f)
                        .aspectRatio(1f),
                    shape = MaterialTheme.shapes.small,
                )
                ShimmerBox(
                    modifier = Modifier
                        .weight(1f)
                        .height(14.dp),
                    shape = MaterialTheme.shapes.extraSmall,
                )
            }
        }
    }
}
