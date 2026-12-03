package io.github.musika.mobile.data

import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest

/**
 * Pure helpers for paths relative to the app-managed `Musika/` root.
 *
 * Anything that is absolute, contains `..`, a NUL, a drive letter or a URI
 * scheme is rejected. Both `/` and `\` are accepted as separators on input and
 * normalised to `/`; the returned value is safe to persist in Room.
 */
object SafeRelativePath {

    private val driveLetter = Regex("^[A-Za-z]:")

    fun sanitise(raw: String?): String? {
        if (raw == null) return null
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return null
        if (trimmed.indexOf('\u0000') >= 0) return null

        val unified = trimmed.replace('\\', '/')
        if (unified.startsWith("/")) return null
        if (driveLetter.containsMatchIn(unified)) return null

        val out = ArrayList<String>()
        for (segment in unified.split('/')) {
            when (segment) {
                "", "." -> continue
                ".." -> return null
                else -> {
                    if (segment.length > 255) return null
                    out.add(segment)
                }
            }
        }
        if (out.isEmpty()) return null
        return out.joinToString("/")
    }

    /**
     * Resolve [raw] under [root], returning null when it escapes the root.
     * Canonicalisation also defeats symlinks that point outside the root.
     */
    fun resolve(root: File, raw: String?): File? {
        val relative = sanitise(raw) ?: return null
        val rootCanonical = root.canonicalFile
        val candidate = File(rootCanonical, relative).canonicalFile
        val prefix = rootCanonical.path + File.separator
        return if (candidate.path == rootCanonical.path || candidate.path.startsWith(prefix)) {
            candidate
        } else {
            null
        }
    }

    /** Relative `/`-separated path for [file] if it lives under [root]. */
    fun relativeTo(root: File, file: File): String? {
        val rootCanonical = root.canonicalFile
        val fileCanonical = file.canonicalFile
        val prefix = rootCanonical.path + File.separator
        if (!fileCanonical.path.startsWith(prefix)) return null
        return fileCanonical.path.removePrefix(prefix).replace(File.separatorChar, '/')
    }
}

/**
 * App-managed library storage rooted at
 * `getExternalFilesDir(DIRECTORY_MUSIC)/Musika/`.
 *
 * Every write, delete and trash operation is confined to [root]. Paths passed
 * in are relative paths produced by [SafeRelativePath].
 */
class LibraryStorage(val root: File) {

    val trashDir: File get() = File(root, TRASH_DIR)

    fun ensureRoot(): File {
        if (!root.exists()) root.mkdirs()
        if (!trashDir.exists()) trashDir.mkdirs()
        return root
    }

    fun resolve(relative: String?): File? = SafeRelativePath.resolve(root, relative)

    fun relative(file: File): String? = SafeRelativePath.relativeTo(root, file)

    /** Part file used for a resumable download, next to its final target. */
    fun partFile(relative: String): File? {
        val target = resolve(relative) ?: return null
        val parent = target.parentFile ?: return null
        return File(parent, target.name + PART_SUFFIX)
    }

    fun sha256(file: File): String = file.inputStream().use(::sha256)

    fun sha256(input: java.io.InputStream): String {
        val digest = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(HASH_BUFFER)
        while (true) {
            val read = input.read(buffer)
            if (read < 0) break
            if (read > 0) digest.update(buffer, 0, read)
        }
        return digest.digest().toHex()
    }

    fun sha256Bytes(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).toHex()

    /**
     * Verify [part] and atomically move it to [relative]. On a checksum
     * mismatch the part file is deleted and the previous verified target (if
     * any) is left untouched.
     */
    fun installPart(part: File, relative: String, expectedSha256: String): File? {
        val target = resolve(relative) ?: return null
        if (!part.isFile) return null
        val partRelative = relative(part) ?: return null
        if (partRelative.startsWith(TRASH_DIR + "/")) return null

        val actual = runCatching { sha256(part) }.getOrNull()
        if (actual == null || !actual.equals(expectedSha256, ignoreCase = true)) {
            part.delete()
            return null
        }
        target.parentFile?.mkdirs()
        return try {
            Files.move(
                part.toPath(),
                target.toPath(),
                StandardCopyOption.ATOMIC_MOVE,
                StandardCopyOption.REPLACE_EXISTING,
            )
            target
        } catch (_: Exception) {
            // Some external volumes cannot do an atomic move; fall back to a
            // same-filesystem rename, then a copy+delete.
            runCatching {
                Files.move(part.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING)
            }.getOrElse {
                runCatching {
                    part.copyTo(target, overwrite = true)
                    part.delete()
                }.getOrNull() ?: return null
            }
            target
        }
    }

    fun freeSpaceBytes(): Long {
        ensureRoot()
        return root.usableSpace
    }

    fun hasRoomFor(bytes: Long): Boolean = freeSpaceBytes() >= bytes

    /** Delete a relative path inside the root. Returns true if it was removed. */
    fun delete(relative: String): Boolean {
        val target = resolve(relative) ?: return false
        if (target == root.canonicalFile) return false
        val removed = target.delete()
        pruneEmptyParents(target.parentFile)
        return removed
    }

    /** Move a file into `.trash/` instead of deleting it. */
    fun moveToTrash(relative: String, nowMillis: Long = System.currentTimeMillis()): Boolean {
        val source = resolve(relative) ?: return false
        if (!source.isFile) return false
        val destination = File(trashDir, "${nowMillis}_${relative.replace('/', '_')}")
        destination.parentFile?.mkdirs()
        return source.renameTo(destination) || runCatching {
            Files.move(source.toPath(), destination.toPath(), StandardCopyOption.REPLACE_EXISTING)
            true
        }.getOrDefault(false)
    }

    /** Delete files in `.trash` older than [maxAgeMillis]. Returns the count. */
    fun pruneTrash(maxAgeMillis: Long = DEFAULT_TRASH_AGE_MILLIS, nowMillis: Long = System.currentTimeMillis()): Int {
        if (!trashDir.isDirectory) return 0
        var removed = 0
        trashDir.walkBottomUp().forEach { file ->
            if (file == trashDir) return@forEach
            if (file.isFile) {
                if (nowMillis - file.lastModified() >= maxAgeMillis && file.delete()) removed++
            } else {
                file.delete()
            }
        }
        return removed
    }

    /** Stale `.part` files left by an interrupted download/reconcile. */
    fun deletePartials(): Int {
        if (!root.isDirectory) return 0
        var removed = 0
        root.walkTopDown()
            .onEnter { dir -> dir == root || dir.name != TRASH_DIR }
            .forEach { file ->
                if (file.isFile && file.name.endsWith(PART_SUFFIX) && file.delete()) removed++
            }
        return removed
    }

    /** Audio files under the root, ignoring `.trash` and partial downloads. */
    fun listAudioFiles(): List<File> {
        ensureRoot()
        val results = ArrayList<File>()
        root.walkTopDown()
            .onEnter { dir -> dir == root || dir.name != TRASH_DIR }
            .filter { it.isFile }
            .filter { it.extension.lowercase() in AUDIO_EXTENSIONS }
            .filter { !it.name.endsWith(PART_SUFFIX) }
            .forEach { results.add(it) }
        results.sortBy { it.absolutePath.lowercase() }
        return results
    }

    private fun pruneEmptyParents(start: File?) {
        var current = start
        val canonicalRoot = root.canonicalFile
        while (current != null && current != canonicalRoot && current.isDirectory) {
            if (current.list()?.isEmpty() == true) {
                if (!current.delete()) return
            } else {
                return
            }
            current = current.parentFile
        }
    }

    private fun ByteArray.toHex(): String = joinToString("") { "%02x".format(it) }

    companion object {
        const val TRASH_DIR = ".trash"
        const val PART_SUFFIX = ".part"
        private const val HASH_BUFFER = 1024 * 1024
        const val DEFAULT_TRASH_AGE_MILLIS = 7L * 24 * 60 * 60 * 1000
        val AUDIO_EXTENSIONS = setOf(
            "mp3", "flac", "m4a", "m4b", "mp4", "ogg", "oga", "opus", "wav", "aiff", "aif", "ape", "wma",
        )
    }
}

/** Embedded artwork cache, keyed by content hash. Lives in `cacheDir/art`. */
class ArtworkCache(private val directory: File) {

    fun fileFor(hash: String): File? {
        val safe = SafeRelativePath.sanitise(hash) ?: return null
        val candidate = File(directory, safe)
        return if (candidate.isFile) candidate else null
    }

    /** Store [bytes] and return the absolute cache path, or null on failure. */
    fun put(bytes: ByteArray): String? {
        if (bytes.isEmpty()) return null
        val hash = sha256(bytes)
        val target = File(directory, hash)
        if (target.isFile) return target.absolutePath
        return runCatching {
            directory.mkdirs()
            val part = File(directory, "$hash.part")
            part.writeBytes(bytes)
            Files.move(part.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING)
            target.absolutePath
        }.getOrNull()
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
}
