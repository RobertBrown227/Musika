package io.github.musika.mobile.data

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.PrimaryKey

/**
 * Single-row sync bookkeeping. Pairing secrets deliberately live in encrypted
 * storage, never here.
 */
@Entity(tableName = "sync_state")
data class SyncStateEntity(
    @PrimaryKey
    @ColumnInfo(name = "id")
    val id: Int = SINGLETON_ID,
    @ColumnInfo(name = "device_id")
    val deviceId: String? = null,
    @ColumnInfo(name = "server_url")
    val serverUrl: String? = null,
    @ColumnInfo(name = "last_sync_at")
    val lastSyncAt: Double = 0.0,
    @ColumnInfo(name = "last_manifest_at")
    val lastManifestAt: Double = 0.0,
    @ColumnInfo(name = "last_report_json")
    val lastReportJson: String? = null,
    @ColumnInfo(name = "schema")
    val schema: String? = null,
    @ColumnInfo(name = "updated_at")
    val updatedAt: Double = 0.0,
) {
    companion object {
        const val SINGLETON_ID = 1
    }
}
