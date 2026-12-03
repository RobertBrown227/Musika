package io.github.musika.mobile.data

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase
import io.github.musika.mobile.data.dao.AlbumDao
import io.github.musika.mobile.data.dao.ArtistDao
import io.github.musika.mobile.data.dao.PlaylistDao
import io.github.musika.mobile.data.dao.SearchDao
import io.github.musika.mobile.data.dao.SyncStateDao
import io.github.musika.mobile.data.dao.TrackDao

@Database(
    entities = [
        TrackEntity::class,
        AlbumEntity::class,
        ArtistEntity::class,
        PlaylistEntity::class,
        PlaylistTrackEntity::class,
        SyncStateEntity::class,
    ],
    version = MusikaDatabase.VERSION,
    exportSchema = true,
)
abstract class MusikaDatabase : RoomDatabase() {

    abstract fun trackDao(): TrackDao
    abstract fun albumDao(): AlbumDao
    abstract fun artistDao(): ArtistDao
    abstract fun playlistDao(): PlaylistDao
    abstract fun searchDao(): SearchDao
    abstract fun syncStateDao(): SyncStateDao

    companion object {
        const val VERSION = 1
        private const val NAME = "musika.db"

        fun create(context: Context): MusikaDatabase =
            Room.databaseBuilder(context.applicationContext, MusikaDatabase::class.java, NAME)
                // Room is a rebuildable index; files on disk are the source of
                // truth, so a schema bump may discard and re-reconcile.
                .fallbackToDestructiveMigration(dropAllTables = true)
                .build()

        /** In-memory variant for tests and previews. */
        fun inMemory(context: Context): MusikaDatabase =
            Room.inMemoryDatabaseBuilder(context.applicationContext, MusikaDatabase::class.java)
                .build()
    }
}
