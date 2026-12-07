package io.github.musika.mobile.design

import android.graphics.BitmapFactory
import android.util.LruCache
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toArgb
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * The two colours an artwork contributes to a screen.
 *
 * [accent] is the vivid one: the play button, the active tab, the seek fill.
 * [accentDeep] is its quieter companion, used for the page gradient so the top
 * of the screen belongs to the record without washing out the text on it.
 */
data class ArtColors(
    val accent: Color,
    val accentDeep: Color,
    val onAccent: Color,
    /** False when the artwork had no usable hue and the brand pair was used. */
    val fromArt: Boolean,
)

/**
 * Pulls a palette out of the current artwork.
 *
 * The cover of the album being shown, or the artist's portrait, decides the
 * page colour. Extraction is a weighted hue histogram over a 32 px thumbnail:
 * near-greys are ignored (they carry no identity), and the second hue is forced
 * at least 90 degrees away so the gradient has two distinct ends instead of one
 * muddy colour.
 */
object ArtPalette {

    /** Brand fallback: the cyan/magenta pair from the desktop icon. */
    val Brand = ArtColors(
        accent = Color(0xFF22D3EE),
        accentDeep = Color(0xFFB36BFF),
        onAccent = Color(0xFF04121A),
        fromArt = false,
    )

    private const val THUMB = 32
    private const val BUCKETS = 24
    private val cache = LruCache<String, ArtColors>(48)

    /** The palette for [path] if it has already been extracted. */
    fun cached(path: String?): ArtColors? =
        path?.let { cache.get(it) } ?: if (path.isNullOrBlank()) Brand else null

    /** Blocking extraction. Call from a background dispatcher. */
    fun load(path: String?): ArtColors {
        if (path.isNullOrBlank()) return Brand
        cached(path)?.let { return it }
        val pixels = runCatching { thumbnail(path) }.getOrNull()
            ?: return Brand.also { cache.put(path, it) }
        val colors = fromPixels(pixels)
        cache.put(path, colors)
        return colors
    }

    /**
     * The palette for a thumbnail's pixels, as ARGB ints.
     *
     * Pure and deterministic so it can be tested without a Bitmap.
     */
    fun fromPixels(pixels: IntArray): ArtColors {
        val weight = DoubleArray(BUCKETS)
        var total = 0.0
        for (argb in pixels) {
            val alpha = (argb ushr 24) and 0xFF
            if (alpha < 32) continue
            val r = (argb ushr 16) and 0xFF
            val g = (argb ushr 8) and 0xFF
            val b = argb and 0xFF
            val (h, s, v) = rgbToHsv(r, g, b)
            // Greys, blown highlights and near-black shadows say nothing about
            // the record, so they do not get a vote.
            if (s < 0.16f || v < 0.10f || v > 0.97f) continue
            val bucket = ((h / 360f) * BUCKETS).toInt() % BUCKETS
            val mass = s * (0.35 + v)
            weight[bucket] += mass
            // Neighbouring buckets share the vote so a narrow hue peak is not
            // lost to histogram edges.
            weight[(bucket + 1) % BUCKETS] += mass * 0.25
            weight[(bucket + BUCKETS - 1) % BUCKETS] += mass * 0.25
            total += mass
        }
        if (total < 0.5) return monochrome(pixels)

        val dominant = weight.indices.maxByOrNull { weight[it] } ?: return Brand
        var second = -1
        var best = -1.0
        for (i in weight.indices) {
            val distance = angularDistance(i, dominant, BUCKETS)
            if (distance < BUCKETS / 2) continue // at least 90 degrees away
            if (weight[i] > best) {
                best = weight[i]
                second = i
            }
        }
        if (second < 0) second = (dominant + BUCKETS / 3) % BUCKETS

        val hueA = bucketHue(dominant)
        val hueB = bucketHue(second)
        val accent = hsvColor(hueA, 0.70f, 0.94f)
        val deep = hsvColor(hueB, 0.62f, 0.46f)
        val ink = if (luminance(accent) > 0.58f) Color(0xFF07080B) else Color(0xFFF7F8FA)
        return ArtColors(accent = accent, accentDeep = deep, onAccent = ink, fromArt = true)
    }

    private fun thumbnail(path: String): IntArray {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(path, bounds)
        val shortest = min(bounds.outWidth, bounds.outHeight).coerceAtLeast(1)
        var sample = 1
        while (shortest / (sample * 2) >= THUMB) sample *= 2
        val options = BitmapFactory.Options().apply {
            inSampleSize = sample
            inPreferredConfig = android.graphics.Bitmap.Config.ARGB_8888
        }
        val bitmap = BitmapFactory.decodeFile(path, options) ?: return IntArray(0)
        return try {
            val scaled = if (max(bitmap.width, bitmap.height) > THUMB) {
                val ratio = THUMB.toFloat() / max(bitmap.width, bitmap.height)
                android.graphics.Bitmap.createScaledBitmap(
                    bitmap,
                    max(1, (bitmap.width * ratio).roundToInt()),
                    max(1, (bitmap.height * ratio).roundToInt()),
                    true,
                )
            } else {
                bitmap
            }
            val pixels = IntArray(scaled.width * scaled.height)
            scaled.getPixels(pixels, 0, scaled.width, 0, 0, scaled.width, scaled.height)
            if (scaled !== bitmap) scaled.recycle()
            pixels
        } finally {
            bitmap.recycle()
        }
    }
}

/** Remembers the palette for [artPath], extracting off the main thread. */
@Composable
fun rememberArtColors(artPath: String?): ArtColors {
    val state by produceState(
        initialValue = ArtPalette.cached(artPath) ?: ArtPalette.Brand,
        key1 = artPath,
    ) {
        value = withContext(Dispatchers.IO) { ArtPalette.load(artPath) }
    }
    return state
}

/**
 * The palette for a monochrome cover.
 *
 * A black-and-white record gets a graphite page and a light ink accent, not the
 * brand cyan: the page still belongs to the artwork, and the app never falls
 * back to a blue-purple gradient that has nothing to do with the music.
 */
private fun monochrome(pixels: IntArray): ArtColors {
    var sum = 0.0
    var count = 0
    for (argb in pixels) {
        val alpha = (argb ushr 24) and 0xFF
        if (alpha < 32) continue
        val r = (argb ushr 16) and 0xFF
        val g = (argb ushr 8) and 0xFF
        val b = argb and 0xFF
        sum += 0.2126 * r + 0.7152 * g + 0.0722 * b
        count += 1
    }
    if (count == 0) return ArtPalette.Brand
    val mean = (sum / count / 255.0).toFloat()
    // Light records get a pale ink and a mid graphite page; dark ones keep a
    // near-white ink so the play button never disappears into the art.
    val ink = if (mean > 0.5f) 0.94f else 0.88f
    return ArtColors(
        accent = Color(red = ink, green = ink, blue = ink * 0.985f),
        accentDeep = Color(0xFF23262D),
        onAccent = Color(0xFF07080B),
        fromArt = true,
    )
}

private fun angularDistance(a: Int, b: Int, buckets: Int): Int {
    val diff = abs(a - b)
    return min(diff, buckets - diff)
}

private fun bucketHue(bucket: Int): Float = (bucket + 0.5f) * (360f / 24)

private fun rgbToHsv(r: Int, g: Int, b: Int): Triple<Float, Float, Float> {
    val rf = r / 255f
    val gf = g / 255f
    val bf = b / 255f
    val maxC = max(rf, max(gf, bf))
    val minC = min(rf, min(gf, bf))
    val delta = maxC - minC
    val saturation = if (maxC <= 0f) 0f else delta / maxC
    val hue = when {
        delta <= 0.00001f -> 0f
        maxC == rf -> 60f * (((gf - bf) / delta) % 6f)
        maxC == gf -> 60f * (((bf - rf) / delta) + 2f)
        else -> 60f * (((rf - gf) / delta) + 4f)
    }
    val hueWrapped = if (hue < 0f) hue + 360f else hue
    return Triple(hueWrapped, saturation, maxC)
}

private fun hsvColor(hue: Float, saturation: Float, value: Float): Color {
    val c = value * saturation
    val h = (hue % 360f) / 60f
    val x = c * (1 - abs(h % 2f - 1))
    val (r1, g1, b1) = when (h.toInt()) {
        0 -> Triple(c, x, 0f)
        1 -> Triple(x, c, 0f)
        2 -> Triple(0f, c, x)
        3 -> Triple(0f, x, c)
        4 -> Triple(x, 0f, c)
        else -> Triple(c, 0f, x)
    }
    val m = value - c
    return Color(
        red = (r1 + m).coerceIn(0f, 1f),
        green = (g1 + m).coerceIn(0f, 1f),
        blue = (b1 + m).coerceIn(0f, 1f),
        alpha = 1f,
    )
}

private fun luminance(color: Color): Double {
    val argb = color.toArgb()
    val r = ((argb ushr 16) and 0xFF) / 255.0
    val g = ((argb ushr 8) and 0xFF) / 255.0
    val b = (argb and 0xFF) / 255.0
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
}
