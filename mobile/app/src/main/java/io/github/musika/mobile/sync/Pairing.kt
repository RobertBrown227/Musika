package io.github.musika.mobile.sync

import java.net.URI
import java.net.URLDecoder

/** Content of the desktop QR: `musika://pair?v=1&url=...&code=...&name=...`. */
data class PairPayload(
    val serverUrl: String,
    val code: String,
    val serverName: String,
)

/**
 * Pure parsing helpers for the pairing payload and the printed pair code.
 * Kept free of Android types so they run as JVM unit tests.
 */
object Pairing {

    private const val ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

    /** Parses a scanned QR or a pasted `musika://pair?...` link. */
    fun parseUri(raw: String): PairPayload? {
        val text = raw.trim()
        if (text.isEmpty()) return null
        val uri = runCatching { URI(text) }.getOrNull() ?: return null
        if (!uri.scheme.equals("musika", ignoreCase = true)) return null
        if (!uri.host.equals("pair", ignoreCase = true)) return null
        val params = parseQuery(uri.rawQuery ?: uri.query)
        val url = params["url"]?.trimEnd('/') ?: return null
        if (!url.startsWith("http://") && !url.startsWith("https://")) return null
        val code = normalizeCode(params["code"] ?: return null) ?: return null
        return PairPayload(
            serverUrl = url,
            code = code,
            serverName = (params["name"] ?: "").take(64),
        )
    }

    /**
     * Case-insensitive, hyphen/space-tolerant code normalisation. Returns
     * `ABCD-EFGH` or null when the input is not eight valid characters.
     */
    fun normalizeCode(raw: String): String? {
        val letters = raw.uppercase().filter { it.isLetterOrDigit() }
        if (letters.length != 8) return null
        if (letters.any { it !in ALPHABET }) return null
        return letters.substring(0, 4) + "-" + letters.substring(4)
    }

    /** Accepts `192.168.1.20:8731` as typed on the phone and returns a base URL. */
    fun normalizeServerUrl(raw: String): String? {
        var text = raw.trim()
        if (text.isEmpty()) return null
        if (!text.startsWith("http://") && !text.startsWith("https://")) {
            text = "http://$text"
        }
        val uri = runCatching { URI(text) }.getOrNull() ?: return null
        if (uri.host.isNullOrBlank()) return null
        return text.trimEnd('/')
    }

    private fun parseQuery(query: String?): Map<String, String> {
        if (query.isNullOrBlank()) return emptyMap()
        return query.split('&').mapNotNull { part ->
            val index = part.indexOf('=')
            if (index <= 0) return@mapNotNull null
            val key = URLDecoder.decode(part.substring(0, index), "UTF-8")
            val value = URLDecoder.decode(part.substring(index + 1), "UTF-8")
            key to value
        }.toMap()
    }
}
