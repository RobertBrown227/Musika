package io.github.musika.mobile.sync

import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/**
 * Live sync state shared by the foreground service and the Sync screen.
 *
 * Process-scoped on purpose: the service may outlive the activity, and the UI
 * must be able to re-attach and show the same progress. Contains no secrets.
 */
object SyncRuntime {

    data class UiState(
        val running: Boolean = false,
        val stage: String = "",
        val filesDone: Int = 0,
        val filesTotal: Int = 0,
        val bytes: Long = 0,
        val current: String = "",
        val result: SyncResult? = null,
    )

    private val _state = MutableStateFlow(UiState())
    val state: StateFlow<UiState> = _state

    /** Set by the Cancel action; the repository checks it between files. */
    val cancelRequested = AtomicBoolean(false)

    fun update(progress: SyncProgress) {
        _state.value = _state.value.copy(
            running = progress.stage != "done",
            stage = progress.stage,
            filesDone = progress.filesDone,
            filesTotal = progress.filesTotal,
            bytes = progress.bytes,
            current = progress.current,
        )
    }

    fun finished(result: SyncResult) {
        _state.value = _state.value.copy(running = false, result = result, stage = result.status)
    }

    fun reset() {
        cancelRequested.set(false)
        _state.value = UiState()
    }

    fun start(stage: String = "manifest") {
        cancelRequested.set(false)
        _state.value = UiState(running = true, stage = stage)
    }
}
