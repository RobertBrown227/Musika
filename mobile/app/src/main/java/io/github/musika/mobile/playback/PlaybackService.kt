package io.github.musika.mobile.playback

import android.Manifest
import android.app.PendingIntent
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.content.ContextCompat
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.session.DefaultMediaNotificationProvider
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import io.github.musika.mobile.MainActivity

/**
 * Background playback host. The service owns the only ExoPlayer instance; the
 * UI talks to it through [PlaybackController] and a Media3 MediaController.
 *
 * The AndroidManifest entry (service + `mediaPlayback` foreground type and the
 * media-button receiver) is owned by the app-shell task. Nothing here starts
 * playback on its own: a newly created service has an empty queue and
 * `playWhenReady == false`.
 */
class PlaybackService : MediaSessionService() {

    private var mediaSession: MediaSession? = null
    private var player: ExoPlayer? = null
    private lateinit var snapshots: PlaybackSnapshotStore

    override fun onCreate() {
        super.onCreate()
        snapshots = PlaybackSnapshotStore(this)

        val exoPlayer = ExoPlayer.Builder(this)
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(C.USAGE_MEDIA)
                    .setContentType(C.AUDIO_CONTENT_TYPE_MUSIC)
                    .build(),
                /* handleAudioFocus = */ true,
            )
            .setHandleAudioBecomingNoisy(true)
            .setSeekBackIncrementMs(SEEK_INCREMENT_MS)
            .setSeekForwardIncrementMs(SEEK_INCREMENT_MS)
            .build()

        // Gapless transitions are ExoPlayer's default where the extractor and
        // decoder expose gapless metadata; pausing at item boundaries would
        // defeat it.
        exoPlayer.setPauseAtEndOfMediaItems(false)
        exoPlayer.repeatMode = (snapshots.load()?.repeat ?: RepeatMode.OFF).toPlayerRepeatMode()

        // WAKE_LOCK is a normal permission declared by the app shell. Guard the
        // call so a missing declaration degrades to no wake lock instead of a
        // crash at service creation.
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.WAKE_LOCK) ==
            PackageManager.PERMISSION_GRANTED
        ) {
            exoPlayer.setWakeMode(C.WAKE_MODE_LOCAL)
        }

        player = exoPlayer

        mediaSession = MediaSession.Builder(this, exoPlayer)
            .setSessionActivity(openAppIntent())
            .build()

        setMediaNotificationProvider(
            DefaultMediaNotificationProvider(this).apply {
                setSmallIcon(androidx.media3.session.R.drawable.media3_notification_small_icon)
            },
        )
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? =
        mediaSession

    /**
     * Swiping the app away while paused ends the service; while playing it keeps
     * running so audio and the notification survive the task removal.
     */
    override fun onTaskRemoved(rootIntent: Intent?) {
        if (player?.playWhenReady != true) {
            stopSelf()
        }
        super.onTaskRemoved(rootIntent)
    }

    override fun onDestroy() {
        persistSnapshot()
        mediaSession?.release()
        mediaSession = null
        player?.release()
        player = null
        super.onDestroy()
    }

    private fun persistSnapshot() {
        val current = player ?: return
        val snapshot = current.toSnapshot(shuffle = snapshots.load()?.shuffle ?: false) ?: return
        snapshots.save(snapshot)
    }

    private fun openAppIntent(): PendingIntent {
        val intent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        return PendingIntent.getActivity(
            this,
            /* requestCode = */ 0,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
    }

    private companion object {
        const val SEEK_INCREMENT_MS = 10_000L
    }
}
