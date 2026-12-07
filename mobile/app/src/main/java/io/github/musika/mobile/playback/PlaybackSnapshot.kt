package io.github.musika.mobile.playback

import android.content.Context
import androidx.media3.common.Player
import org.json.JSONArray
import org.json.JSONObject

/**
 * What is needed to rebuild the queue after the app is killed. Only ids are
 * stored; the UI resolves them against the library and calls
 * [PlaybackController.setQueue] with `play = false`, so restoring never starts
 * audio on its own.
 */
data class PlaybackSnapshot(
    val mediaIds: List<String>,
    val index: Int,
    val positionMs: Long,
    val shuffle: Boolean,
    val repeat: RepeatMode,
)

/** Small SharedPreferences-backed store shared by the service and controller. */
class PlaybackSnapshotStore(context: Context) {
    private val prefs = context.applicationContext
        .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    fun save(snapshot: PlaybackSnapshot) {
        val ids = JSONArray().apply { snapshot.mediaIds.forEach { put(it) } }
        prefs.edit()
            .putString(KEY_IDS, ids.toString())
            .putInt(KEY_INDEX, snapshot.index.coerceAtLeast(0))
            .putLong(KEY_POSITION, snapshot.positionMs.coerceAtLeast(0L))
            .putBoolean(KEY_SHUFFLE, snapshot.shuffle)
            .putString(KEY_REPEAT, snapshot.repeat.name)
            .apply()
    }

    fun load(): PlaybackSnapshot? {
        val raw = prefs.getString(KEY_IDS, null) ?: return null
        val ids = runCatching {
            val array = JSONArray(raw)
            List(array.length()) { index -> array.optString(index) }
                .filter { it.isNotBlank() }
        }.getOrNull() ?: return null
        if (ids.isEmpty()) return null

        val repeat = prefs.getString(KEY_REPEAT, null)
            ?.let { name -> RepeatMode.entries.firstOrNull { it.name == name } }
            ?: RepeatMode.OFF

        return PlaybackSnapshot(
            mediaIds = ids,
            index = prefs.getInt(KEY_INDEX, 0).coerceIn(0, ids.lastIndex),
            positionMs = prefs.getLong(KEY_POSITION, 0L).coerceAtLeast(0L),
            shuffle = prefs.getBoolean(KEY_SHUFFLE, false),
            repeat = repeat,
        )
    }

    fun clear() {
        prefs.edit().clear().apply()
    }

    private companion object {
        const val PREFS_NAME = "musika_playback"
        const val KEY_IDS = "queue_ids"
        const val KEY_INDEX = "queue_index"
        const val KEY_POSITION = "position_ms"
        const val KEY_SHUFFLE = "shuffle"
        const val KEY_REPEAT = "repeat"
    }
}

/** Media3 repeat-mode mapping. Kept here so the pure model stays Android-free. */
internal fun RepeatMode.toPlayerRepeatMode(): Int = when (this) {
    RepeatMode.OFF -> Player.REPEAT_MODE_OFF
    RepeatMode.ALL -> Player.REPEAT_MODE_ALL
    RepeatMode.ONE -> Player.REPEAT_MODE_ONE
}

internal fun repeatModeFromPlayer(playerRepeatMode: Int): RepeatMode = when (playerRepeatMode) {
    Player.REPEAT_MODE_ALL -> RepeatMode.ALL
    Player.REPEAT_MODE_ONE -> RepeatMode.ONE
    else -> RepeatMode.OFF
}

/** Serialises the current player queue for the next launch. */
internal fun Player.toSnapshot(shuffle: Boolean): PlaybackSnapshot? {
    if (mediaItemCount == 0) return null
    val ids = (0 until mediaItemCount).map { getMediaItemAt(it).mediaId }
    return PlaybackSnapshot(
        mediaIds = ids,
        index = currentMediaItemIndex.coerceAtLeast(0),
        positionMs = currentPosition.coerceAtLeast(0L),
        shuffle = shuffle,
        repeat = repeatModeFromPlayer(repeatMode),
    )
}

/** The subset of a JSON snapshot description used by tests/tools if needed. */
internal fun PlaybackSnapshot.toJson(): String = JSONObject().apply {
    put("media_ids", JSONArray(mediaIds))
    put("index", index)
    put("position_ms", positionMs)
    put("shuffle", shuffle)
    put("repeat", repeat.name)
}.toString()
