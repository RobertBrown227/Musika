package io.github.musika.mobile.sync

import io.github.musika.mobile.data.LibraryStorage
import java.io.File
import java.io.FileOutputStream

/**
 * Resumable, verified audio downloads.
 *
 * A download streams into the sibling `.part` file (appending when the server
 * answers a `Range` request with `206`), verifies the SHA-256 and only then
 * atomically renames it into place. A cancelled or failed download leaves the
 * `.part` file for the next attempt and never touches the verified original.
 */
class Downloader(private val storage: LibraryStorage) {

    /** Returns the verified file, or null when the transfer failed. */
    fun download(
        client: SyncClient,
        sha256: String,
        relativePath: String,
        expectedSize: Long,
        onBytes: (Long) -> Unit = {},
        isCancelled: () -> Boolean = { false },
    ): File? {
        val target = storage.resolve(relativePath) ?: return null
        target.parentFile?.mkdirs()
        val part = storage.partFile(relativePath) ?: return null

        var offset = part.length()
        if (expectedSize > 0 && offset > expectedSize) {
            part.delete()
            offset = 0
        }
        if (expectedSize > 0 && part.length() == expectedSize) {
            storage.installPart(part, relativePath, sha256)?.let { return it }
            part.delete()
            offset = 0
        }

        val response = client.openFile(sha256, offset.takeIf { it > 0 })
        response.use {
            if (!it.isSuccessful) return null
            val append = offset > 0 && it.code == 206
            if (!append) offset = 0
            val body = it.body ?: return null
            body.byteStream().use { input ->
                FileOutputStream(part, append).use { output ->
                    val buffer = ByteArray(BUFFER)
                    var total = offset
                    while (true) {
                        if (isCancelled()) return null
                        val read = input.read(buffer)
                        if (read < 0) break
                        output.write(buffer, 0, read)
                        total += read
                        onBytes(read.toLong())
                    }
                    output.fd.sync()
                    if (expectedSize > 0 && total != expectedSize) return null
                }
            }
        }
        return storage.installPart(part, relativePath, sha256)
    }

    private companion object {
        const val BUFFER = 64 * 1024
    }
}
