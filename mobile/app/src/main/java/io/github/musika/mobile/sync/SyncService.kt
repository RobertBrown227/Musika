package io.github.musika.mobile.sync

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.IBinder
import androidx.core.app.NotificationCompat
import io.github.musika.mobile.MainActivity
import io.github.musika.mobile.MusikaApp
import io.github.musika.mobile.R
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Foreground service that runs one sync and survives the activity.
 *
 * Progress is mirrored into [SyncRuntime] so the Sync screen can re-attach;
 * the notification carries the same numbers plus a Cancel action.
 */
class SyncService : Service() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_CANCEL -> SyncRuntime.cancelRequested.set(true)
            else -> startSync()
        }
        return START_NOT_STICKY
    }

    private fun startSync() {
        SyncRuntime.start()
        ensureChannel()
        startForeground(NOTIFICATION_ID, buildNotification(indeterminate = true))
        scope.launch {
            val container = (application as MusikaApp).container
            val result = container.syncRepository.run(
                progress = { progress ->
                    SyncRuntime.update(progress)
                    notify(buildNotification(indeterminate = false))
                },
                isCancelled = { SyncRuntime.cancelRequested.get() },
            )
            SyncRuntime.finished(result)
            withContext(Dispatchers.Main) {
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
            }
        }
    }

    private fun ensureChannel() {
        val manager = getSystemService(NotificationManager::class.java) ?: return
        if (manager.getNotificationChannel(CHANNEL_ID) != null) return
        manager.createNotificationChannel(
            NotificationChannel(
                CHANNEL_ID,
                "Device sync",
                NotificationManager.IMPORTANCE_LOW,
            ).apply {
                description = "Progress while sending music to or from your phone"
            },
        )
    }

    private fun buildNotification(indeterminate: Boolean): Notification {
        val state = SyncRuntime.state.value
        val open = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val cancel = PendingIntent.getService(
            this,
            1,
            Intent(this, SyncService::class.java).setAction(ACTION_CANCEL),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val text = when (state.stage) {
            "manifest" -> "Reading the library…"
            "transfer" -> "${state.filesDone} of ${state.filesTotal} songs · ${formatBytes(state.bytes)}"
            "library" -> "Updating the library…"
            "cleanup" -> "Mirroring removed songs…"
            "state", "report" -> "Reporting back to the computer…"
            else -> "Preparing…"
        }
        val builder = NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_sync)
            .setContentTitle("Syncing with your computer")
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .addAction(R.drawable.ic_stat_sync, "Cancel", cancel)
        if (indeterminate || state.filesTotal <= 0) {
            builder.setProgress(0, 0, true)
        } else {
            builder.setProgress(state.filesTotal, state.filesDone, false)
        }
        return builder.build()
    }

    private fun notify(notification: Notification) {
        runCatching {
            getSystemService(NotificationManager::class.java)?.notify(NOTIFICATION_ID, notification)
        }
    }

    companion object {
        const val ACTION_SYNC = "io.github.musika.mobile.sync.START"
        const val ACTION_CANCEL = "io.github.musika.mobile.sync.CANCEL"
        private const val CHANNEL_ID = "sync"
        private const val NOTIFICATION_ID = 41

        fun start(context: Context) {
            val intent = Intent(context, SyncService::class.java).setAction(ACTION_SYNC)
            context.startForegroundService(intent)
        }

        fun cancel(context: Context) {
            SyncRuntime.cancelRequested.set(true)
        }
    }
}
