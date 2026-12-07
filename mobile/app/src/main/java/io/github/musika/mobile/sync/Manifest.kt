package io.github.musika.mobile.sync

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * `musika-sync/1` payloads.
 *
 * The server is the authority for what each field means; see
 * `docs/sync-protocol.md` in the desktop repo. Unknown keys are ignored so the
 * phone keeps working when the desktop adds fields.
 */
object SyncSchema {
    const val NAME = "musika-sync/1"
}

@Serializable
data class PingInfo(
    val schema: String = "",
    val protocol: String? = null,
    val name: String = "",
    val version: String? = null,
    @SerialName("pairing_required") val pairingRequired: Boolean = false,
    @SerialName("paired_devices") val pairedDevices: Int = 0,
)

@Serializable
data class PairRequest(
    val schema: String = SyncSchema.NAME,
    val code: String,
    val device: PairDeviceInfo,
)

@Serializable
data class PairDeviceInfo(
    val name: String,
    val model: String,
    val android: String,
    @SerialName("app_version") val appVersion: String,
)

@Serializable
data class PairResponse(
    val schema: String = "",
    @SerialName("device_id") val deviceId: String = "",
    val secret: String = "",
    val server: PairServerInfo? = null,
)

@Serializable
data class PairServerInfo(
    val name: String = "",
    val version: String? = null,
    val protocol: String? = null,
)

@Serializable
data class SyncManifest(
    val schema: String = "",
    @SerialName("generated_at") val generatedAt: String? = null,
    @SerialName("device_id") val deviceId: String? = null,
    val library: ManifestLibrary? = null,
    val settings: ManifestSettings? = null,
    val tracks: List<ManifestTrack> = emptyList(),
    val artists: List<ManifestArtist> = emptyList(),
    val playlists: List<ManifestPlaylist> = emptyList(),
    val excluded: List<ManifestExclusion> = emptyList(),
)

@Serializable
data class ManifestLibrary(val name: String = "", val version: String = "")

@Serializable
data class ManifestSettings(
    @SerialName("include_lyrics") val includeLyrics: Boolean = true,
    @SerialName("include_art") val includeArt: Boolean = true,
    @SerialName("remove_missing") val removeMissing: Boolean = true,
)

@Serializable
data class ManifestTrack(
    val id: Long = 0,
    val sha256: String = "",
    val size: Long = 0,
    val path: String = "",
    val title: String = "",
    val artist: String? = null,
    val album: String? = null,
    @SerialName("album_artist") val albumArtist: String? = null,
    @SerialName("track_no") val trackNo: Int? = null,
    @SerialName("disc_no") val discNo: Int? = null,
    val year: Int? = null,
    val genre: String? = null,
    val duration: Double? = null,
    val rating: Int = 0,
    val favorite: Boolean = false,
    @SerialName("curation_updated_at") val curationUpdatedAt: Double = 0.0,
    @SerialName("art_sha256") val artSha256: String? = null,
    val lyrics: ManifestLyrics? = null,
)

@Serializable
data class ManifestLyrics(
    val synced: String? = null,
    val plain: String? = null,
    val source: String? = null,
)

@Serializable
data class ManifestArtist(
    val name: String = "",
    @SerialName("art_sha256") val artSha256: String? = null,
    val size: Long = 0,
    val file: String? = null,
)

@Serializable
data class ManifestPlaylist(
    val name: String = "",
    val smart: Boolean = false,
    val hashes: List<String> = emptyList(),
)

@Serializable
data class ManifestExclusion(
    val id: Long? = null,
    val path: String? = null,
    val reason: String? = null,
)

@Serializable
data class ReportEntry(
    val sha256: String,
    @SerialName("play_count") val playCount: Int = 0,
    @SerialName("last_played") val lastPlayed: Double? = null,
    val rating: Int = 0,
    val favorite: Boolean = false,
    @SerialName("updated_at") val updatedAt: Double = 0.0,
)

@Serializable
data class ReportRequest(
    val schema: String = SyncSchema.NAME,
    @SerialName("device_id") val deviceId: String,
    val reports: List<ReportEntry>,
)

@Serializable
data class ReportResponse(
    val applied: Int = 0,
    val ignored: Int = 0,
    val conflicts: List<String> = emptyList(),
    val unknown: List<String> = emptyList(),
)

@Serializable
data class InstalledFile(
    val sha256: String,
    val size: Long = 0,
    @SerialName("verified_at") val verifiedAt: Double = 0.0,
)

@Serializable
data class StorageInfo(
    @SerialName("used_bytes") val usedBytes: Long? = null,
    @SerialName("free_bytes") val freeBytes: Long? = null,
    @SerialName("total_bytes") val totalBytes: Long? = null,
)

@Serializable
data class StateRequest(
    val schema: String = SyncSchema.NAME,
    @SerialName("device_id") val deviceId: String,
    @SerialName("manifest_generated_at") val manifestGeneratedAt: String? = null,
    val installed: List<InstalledFile> = emptyList(),
    val storage: StorageInfo? = null,
)

@Serializable
data class StateResponse(
    val accepted: Int = 0,
    val removed: Int = 0,
    val bytes: Long = 0,
)

@Serializable
data class ApiError(val error: String = "", val message: String = "")
