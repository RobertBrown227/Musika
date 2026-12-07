package io.github.musika.mobile.sync

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/**
 * Encrypted pairing storage.
 *
 * The device id and secret live in [EncryptedSharedPreferences], whose key is
 * held by the Android Keystore. They are never written to Room, logs or the
 * manifest, and [Pairing.secret] is only ever sent as an HMAC key.
 */
class SecureStore(context: Context) {

    data class Pairing(
        val serverUrl: String,
        val serverName: String,
        val deviceId: String,
        val secret: String,
    )

    private val prefs: SharedPreferences = EncryptedSharedPreferences.create(
        context.applicationContext,
        FILE_NAME,
        MasterKey.Builder(context.applicationContext)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build(),
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
    )

    private val _pairing = MutableStateFlow(load())
    val pairing: StateFlow<Pairing?> = _pairing

    fun load(): Pairing? {
        val url = prefs.getString(KEY_URL, null) ?: return null
        val device = prefs.getString(KEY_DEVICE, null) ?: return null
        val secret = prefs.getString(KEY_SECRET, null) ?: return null
        return Pairing(
            serverUrl = url,
            serverName = prefs.getString(KEY_NAME, "") ?: "",
            deviceId = device,
            secret = secret,
        )
    }

    fun save(pairing: Pairing) {
        prefs.edit()
            .putString(KEY_URL, pairing.serverUrl)
            .putString(KEY_NAME, pairing.serverName)
            .putString(KEY_DEVICE, pairing.deviceId)
            .putString(KEY_SECRET, pairing.secret)
            .apply()
        _pairing.value = pairing
    }

    fun clear() {
        prefs.edit().clear().apply()
        _pairing.value = null
    }

    private companion object {
        const val FILE_NAME = "musika_sync_secure"
        const val KEY_URL = "server_url"
        const val KEY_NAME = "server_name"
        const val KEY_DEVICE = "device_id"
        const val KEY_SECRET = "secret"
    }
}
