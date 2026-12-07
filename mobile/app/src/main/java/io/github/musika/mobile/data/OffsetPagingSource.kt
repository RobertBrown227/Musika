package io.github.musika.mobile.data

import androidx.paging.PagingSource
import androidx.paging.PagingState

/**
 * Small offset [PagingSource] used by the paged repository queries. Room's
 * generated paging integration lives in `room-paging`, which this module does
 * not depend on; this keeps the build contract untouched while still giving
 * Paging 3 the page keys, refresh anchor and error reporting it needs.
 */
class OffsetPagingSource<T : Any>(
    private val counter: (suspend () -> Int)? = null,
    private val loader: suspend (limit: Int, offset: Int) -> List<T>,
) : PagingSource<Int, T>() {

    override fun getRefreshKey(state: PagingState<Int, T>): Int? {
        val anchor = state.anchorPosition ?: return null
        return (anchor - state.config.pageSize / 2).coerceAtLeast(0)
    }

    override suspend fun load(params: LoadParams<Int>): LoadResult<Int, T> {
        val offset = (params.key ?: 0).coerceAtLeast(0)
        return try {
            val items = loader(params.loadSize, offset)
            val total = counter?.invoke()
            val hasMore = if (total != null) {
                offset + items.size < total
            } else {
                items.size >= params.loadSize
            }
            LoadResult.Page(
                data = items,
                prevKey = if (offset > 0) (offset - params.loadSize).coerceAtLeast(0) else null,
                nextKey = if (hasMore && items.isNotEmpty()) offset + items.size else null,
            )
        } catch (t: Throwable) {
            LoadResult.Error(t)
        }
    }
}
