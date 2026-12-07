package io.github.musika.mobile.data

import android.content.Context
import android.os.Environment
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import io.github.musika.mobile.sync.SyncRepository
import io.github.musika.mobile.sync.SecureStore
import java.io.File

/**
 * Manual application container (no DI framework). Owns the single Room
 * database, the app-managed storage root and the reconcile importer.
 */
class AppContainer(context: Context) {

    val applicationContext: Context = context.applicationContext

    val database: MusikaDatabase = MusikaDatabase.create(applicationContext)

    val storage: LibraryStorage = LibraryStorage(rootFor(applicationContext))

    val artworkCache: ArtworkCache = ArtworkCache(File(applicationContext.cacheDir, "art"))

    val repository: LibraryRepository = LibraryRepository(database)

    val artworkStore: ArtworkStore = ArtworkStore(artworkCache)

    val secureStore: SecureStore = SecureStore(applicationContext)

    val syncRepository: SyncRepository = SyncRepository(
        repository = repository,
        storage = storage,
        secureStore = secureStore,
        artworkStore = artworkStore,
    )

    val importer: LibraryImporter = LibraryImporter(
        repository = repository,
        storage = storage,
        tagReader = AndroidTagReader(artworkCache),
    )

    /** Long-lived scope for launch-time work; cancelled with the process. */
    val applicationScope: CoroutineScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    /**
     * Reconcile files and Room off the main thread. Failures are contained so a
     * bad file can never crash startup.
     */
    fun launchInitialReconcile() {
        applicationScope.launch {
            runCatching { importer.reconcile() }
        }
    }

    companion object {
        /**
         * `getExternalFilesDir(DIRECTORY_MUSIC)/Musika/`. Falls back to internal
         * storage only when external media storage is unavailable.
         */
        fun rootFor(context: Context): File {
            val base = context.getExternalFilesDir(Environment.DIRECTORY_MUSIC)
                ?: File(context.filesDir, "Music")
            return File(base, LibraryImporter.DEFAULT_ROOT_DIR)
        }
    }
}
