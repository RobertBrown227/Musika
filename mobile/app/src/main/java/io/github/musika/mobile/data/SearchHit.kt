package io.github.musika.mobile.data

import androidx.room.ColumnInfo

/** One row of the cross-entity search result union. */
data class SearchHit(
    @ColumnInfo(name = "kind")
    val kind: String,
    @ColumnInfo(name = "id")
    val id: String,
    @ColumnInfo(name = "title")
    val title: String,
    @ColumnInfo(name = "subtitle")
    val subtitle: String?,
    @ColumnInfo(name = "art_path")
    val artPath: String?,
) {
    companion object {
        const val KIND_TRACK = "track"
        const val KIND_ALBUM = "album"
        const val KIND_ARTIST = "artist"
        const val KIND_PLAYLIST = "playlist"
    }
}
