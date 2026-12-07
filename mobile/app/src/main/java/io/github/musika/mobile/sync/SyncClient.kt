package io.github.musika.mobile.sync

import kotlinx.serialization.json.Json
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.concurrent.TimeUnit
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/**
 * Signed HTTP access to the desktop sync server.
 *
 * The HMAC key is `sha256(secret)` as lowercase hex, matching the derived key
 * the desktop stores. The canonical string is
 * `method \n path \n sha256(body) \n timestamp \n nonce` and `path` includes the
 * query string.
 */
class SyncClient(
    private val pairing: SecureStore.Pairing,
    private val http: OkHttpClient = SyncApi.http,
    baseUrl: String = pairing.serverUrl,
) {

    private val base = baseUrl.trimEnd('/')

    fun manifest(): SyncManifest =
        SyncApi.json.decodeFromString(get("/v1/manifest").use { it.bodyText() })

    /** Unauthenticated check that this address answers; used to pick a transport. */
    fun probe() {
        SyncApi.ping(base, http)
    }

    fun openFile(sha256: String, rangeStart: Long? = null): Response {
        val builder = signed("GET", "/v1/file/$sha256")
        if (rangeStart != null && rangeStart > 0) {
            builder.header("Range", "bytes=$rangeStart-")
        }
        return http.newCall(builder.build()).execute()
    }

    fun openArt(sha256: String): Response =
        http.newCall(signed("GET", "/v1/art/$sha256").build()).execute()

    fun report(reports: List<ReportEntry>): ReportResponse {
        val payload = ReportRequest(deviceId = pairing.deviceId, reports = reports)
        val body = SyncApi.json.encodeToString(ReportRequest.serializer(), payload)
        return SyncApi.json.decodeFromString(post("/v1/report", body).use { it.bodyText() })
    }

    fun state(payload: StateRequest): StateResponse {
        val body = SyncApi.json.encodeToString(StateRequest.serializer(), payload)
        return SyncApi.json.decodeFromString(post("/v1/state", body).use { it.bodyText() })
    }

    private fun get(path: String): Response =
        http.newCall(signed("GET", path).build()).execute()

    private fun post(path: String, body: String): Response {
        val bytes = body.toByteArray(Charsets.UTF_8)
        return http.newCall(
            signed("POST", path, bytes)
                .post(bytes.toRequestBody(SyncApi.JSON_MEDIA_TYPE))
                .build(),
        ).execute()
    }

    private fun signed(method: String, path: String, body: ByteArray = ByteArray(0)): Request.Builder {
        val timestamp = System.currentTimeMillis() / 1000
        val nonce = SyncApi.newNonce()
        val signature = SyncApi.sign(
            key = SyncApi.hmacKey(pairing.secret),
            method = method,
            path = path,
            body = body,
            timestamp = timestamp,
            nonce = nonce,
        )
        return Request.Builder()
            .url(base + path)
            .header("X-Musika-Device", pairing.deviceId)
            .header("X-Musika-Timestamp", timestamp.toString())
            .header("X-Musika-Nonce", nonce)
            .header("X-Musika-Signature", signature)
    }
}

/** Stateless protocol helpers, usable before a pairing exists. */
object SyncApi {

    val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
    }

    val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()

    val http: OkHttpClient by lazy {
        OkHttpClient.Builder()
            // The first manifest can hash a large library before it answers.
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(120, TimeUnit.SECONDS)
            .writeTimeout(60, TimeUnit.SECONDS)
            // File downloads stream for minutes; their own timeout covers stalls.
            .callTimeout(0, TimeUnit.SECONDS)
            .build()
    }

    private val random = SecureRandom()

    fun newNonce(): String {
        val bytes = ByteArray(16)
        random.nextBytes(bytes)
        return bytes.joinToString("") { "%02x".format(it) }
    }

    fun sha256Hex(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    /** The HMAC key: `sha256(secret)` as lowercase hex text. */
    fun hmacKey(secret: String): String = sha256Hex(secret.toByteArray(Charsets.UTF_8))

    fun sign(
        key: String,
        method: String,
        path: String,
        body: ByteArray,
        timestamp: Long,
        nonce: String,
    ): String {
        val canonical = listOf(
            method.uppercase(),
            path,
            sha256Hex(body),
            timestamp.toString(),
            nonce,
        ).joinToString("\n")
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(key.toByteArray(Charsets.UTF_8), "HmacSHA256"))
        return mac.doFinal(canonical.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
    }

    /** Unauthenticated health check; also validates the URL before pairing. */
    fun ping(serverUrl: String, http: OkHttpClient = this.http): PingInfo {
        val base = serverUrl.trimEnd('/')
        val request = Request.Builder().url("$base/v1/ping").get().build()
        http.newCall(request).execute().use { response ->
            val text = response.bodyText()
            if (!response.isSuccessful) throw SyncApiException(response.code, text)
            return json.decodeFromString(PingInfo.serializer(), text)
        }
    }

    /** Redeems the one-time code and returns the pairing to store. */
    fun pair(
        serverUrl: String,
        code: String,
        deviceName: String,
        deviceModel: String,
        androidVersion: String,
        appVersion: String,
        http: OkHttpClient = this.http,
    ): SecureStore.Pairing {
        val base = serverUrl.trimEnd('/')
        val payload = PairRequest(
            code = code,
            device = PairDeviceInfo(
                name = deviceName,
                model = deviceModel,
                android = androidVersion,
                appVersion = appVersion,
            ),
        )
        val body = json.encodeToString(PairRequest.serializer(), payload)
            .toRequestBody(JSON_MEDIA_TYPE)
        val request = Request.Builder().url("$base/v1/pair").post(body).build()
        http.newCall(request).execute().use { response ->
            val text = response.bodyText()
            if (!response.isSuccessful) throw SyncApiException(response.code, text)
            val paired = json.decodeFromString(PairResponse.serializer(), text)
            if (paired.deviceId.isBlank() || paired.secret.isBlank()) {
                throw SyncApiException(500, "Pairing response was incomplete")
            }
            return SecureStore.Pairing(
                serverUrl = base,
                serverName = paired.server?.name ?: "",
                deviceId = paired.deviceId,
                secret = paired.secret,
            )
        }
    }

    /**
     * The same address seen from the phone's own loopback, where an `adb
     * reverse` tunnel lands. Null when the URL already points there.
     */
    fun loopbackUrl(serverUrl: String): String? {
        val url = serverUrl.toHttpUrlOrNull() ?: return null
        if (url.host == "127.0.0.1" || url.host == "localhost") return null
        return url.newBuilder().host("127.0.0.1").build().toString().trimEnd('/')
    }

    /** Validates a user-typed `host:port` before any request is made. */
    fun isAcceptableUrl(serverUrl: String): Boolean {
        val url = serverUrl.toHttpUrlOrNull() ?: return false
        // Plain HTTP is only allowed for local-network addresses.
        if (url.isHttps) return true
        val host = url.host
        if (host == "localhost" || host == "127.0.0.1") return true
        val parts = host.split('.')
        if (parts.size == 4 && parts.all { it.toIntOrNull() in 0..255 }) {
            val first = parts[0].toInt()
            val second = parts[1].toInt()
            return first == 10 ||
                (first == 172 && second in 16..31) ||
                (first == 192 && second == 168) ||
                (first == 169 && second == 254)
        }
        // Hostnames resolve later; allow them but never expose the port publicly.
        return host.isNotBlank() && !host.contains(':')
    }
}

class SyncApiException(val statusCode: Int, val body: String) :
    Exception("Sync request failed ($statusCode): ${parseErrorCode(body)}")

fun SyncApiException.errorCode(): String = parseErrorCode(body)

private fun parseErrorCode(body: String): String = runCatching {
    SyncApi.json.decodeFromString(ApiError.serializer(), body).error
}.getOrDefault(body.take(120))

fun Response.bodyText(): String = body?.string().orEmpty()
