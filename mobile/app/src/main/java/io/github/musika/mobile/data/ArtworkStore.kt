package io.github.musika.mobile.data

/**
 * The app-owned artwork cache as seen by sync.
 *
 * Artwork arrives by content hash (`/v1/art/<sha256>`), is stored under
 * `cacheDir/art` and referenced from `tracks.art_path`. The audio library is
 * never used to hold artwork.
 */
class ArtworkStore(private val cache: ArtworkCache) {

    /** Absolute cache path for a hash, or null when it is not cached yet. */
    fun path(hash: String?): String? {
        if (hash.isNullOrBlank()) return null
        return cache.fileFor(hash)?.absolutePath
    }

    fun has(hash: String?): Boolean = !hash.isNullOrBlank() && cache.fileFor(hash) != null

    /** Store raw bytes and return the absolute cache path. */
    fun put(bytes: ByteArray): String? = cache.put(bytes)
}
