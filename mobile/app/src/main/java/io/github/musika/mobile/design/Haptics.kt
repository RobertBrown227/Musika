@file:Suppress("InlinedApi")

package io.github.musika.mobile.design

import android.os.Build
import android.view.HapticFeedbackConstants
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalView

/**
 * Small semantic haptics surface.
 *
 * Calls go through the View's haptic feedback, so the system "touch feedback"
 * setting and the device's haptic strength are respected automatically. Nothing
 * fires when the user has disabled haptics.
 */
interface MusikaHaptics {
    /** Transport play/pause. */
    fun play()

    /** Rating or favourite toggle; a different weight for removing. */
    fun favourite(active: Boolean)

    /** Sync (or pairing) started. */
    fun syncStart()

    /** Lightweight row/tab selection. */
    fun selection()

    /** Failure or rejected action. */
    fun reject()
}

@Composable
fun rememberMusikaHaptics(): MusikaHaptics {
    val view = LocalView.current
    return remember(view) {
        object : MusikaHaptics {
            private fun perform(primary: Int, fallback: Int) {
                val constant = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) primary else fallback
                view.performHapticFeedback(constant)
            }

            override fun play() = perform(
                HapticFeedbackConstants.CONFIRM,
                HapticFeedbackConstants.CONTEXT_CLICK,
            )

            override fun favourite(active: Boolean) = perform(
                if (active) HapticFeedbackConstants.CONFIRM else HapticFeedbackConstants.CLOCK_TICK,
                HapticFeedbackConstants.CONTEXT_CLICK,
            )

            override fun syncStart() = perform(
                HapticFeedbackConstants.CONFIRM,
                HapticFeedbackConstants.LONG_PRESS,
            )

            override fun selection() = perform(
                HapticFeedbackConstants.CLOCK_TICK,
                HapticFeedbackConstants.CONTEXT_CLICK,
            )

            override fun reject() = perform(
                HapticFeedbackConstants.REJECT,
                HapticFeedbackConstants.LONG_PRESS,
            )
        }
    }
}
