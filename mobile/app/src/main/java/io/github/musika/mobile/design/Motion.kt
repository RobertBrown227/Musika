package io.github.musika.mobile.design

import android.animation.ValueAnimator
import androidx.compose.animation.core.AnimationSpec
import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.Easing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.SpringSpec
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf

/** Curves used across the app. Kept here so screens never invent their own. */
object MusikaEasing {
    /** Material-ish standard curve for enter/exit. */
    val Standard: Easing = CubicBezierEasing(0.2f, 0f, 0f, 1f)

    /** Long, slow-out curve for expansion (Now Playing, sheets). */
    val EmphasizedDecelerate: Easing = CubicBezierEasing(0.05f, 0.7f, 0.1f, 1f)

    /** Symmetric counterpart for collapse. */
    val EmphasizedAccelerate: Easing = CubicBezierEasing(0.3f, 0f, 0.8f, 0.15f)

    val Linear: Easing = LinearEasing
}

/**
 * Motion for one composition.
 *
 * When the system animator duration scale is 0 (Reduce motion / "Remove
 * animations"), every duration collapses to an instant snap. Screens should ask
 * this object for specs instead of hardcoding tween/spring values so the switch
 * is honoured everywhere.
 */
@Immutable
data class MusikaMotion(
    val reduceMotion: Boolean = false,
    val quickMillis: Int = 120,
    val standardMillis: Int = 240,
    val emphasizedMillis: Int = 360,
) {
    fun <T> quick(): AnimationSpec<T> =
        if (reduceMotion) snap() else tween(quickMillis, easing = MusikaEasing.Standard)

    fun <T> standard(): AnimationSpec<T> =
        if (reduceMotion) snap() else tween(standardMillis, easing = MusikaEasing.Standard)

    fun <T> emphasized(): AnimationSpec<T> =
        if (reduceMotion) snap() else tween(emphasizedMillis, easing = MusikaEasing.EmphasizedDecelerate)

    /** Expressive, slightly bouncy spring for shared elements and artwork. */
    fun <T> expressiveSpring(): AnimationSpec<T> =
        if (reduceMotion) {
            snap()
        } else {
            spring(dampingRatio = 0.72f, stiffness = Spring.StiffnessMediumLow)
        }

    /** Settled spring for progress and selection. */
    fun <T> gentleSpring(): AnimationSpec<T> =
        if (reduceMotion) {
            snap()
        } else {
            spring(dampingRatio = 0.9f, stiffness = Spring.StiffnessLow)
        }

    /** Snappy spring for press feedback. */
    fun <T> snappySpring(): AnimationSpec<T> =
        if (reduceMotion) {
            snap()
        } else {
            spring(dampingRatio = 0.62f, stiffness = Spring.StiffnessMedium)
        }

    /** A fixed sprite for the Reduce motion case, useful for slides. */
    val springSpec: SpringSpec<Float>
        get() = spring(dampingRatio = 0.72f, stiffness = Spring.StiffnessMediumLow)
}

val LocalMusikaMotion = staticCompositionLocalOf { MusikaMotion() }

/**
 * Reads the platform animator scale once per composition.
 *
 * Changing the scale triggers a configuration change, so the activity
 * recomposes and this value refreshes. No polling or listener is needed.
 */
@Composable
fun rememberMusikaMotion(): MusikaMotion {
    val animatorsEnabled = ValueAnimator.areAnimatorsEnabled()
    return remember(animatorsEnabled) { MusikaMotion(reduceMotion = !animatorsEnabled) }
}
