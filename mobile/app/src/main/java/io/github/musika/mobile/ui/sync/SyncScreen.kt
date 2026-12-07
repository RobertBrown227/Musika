package io.github.musika.mobile.ui.sync

import android.Manifest
import android.os.Build
import android.text.format.DateUtils
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PhoneAndroid
import androidx.compose.material.icons.filled.QrCodeScanner
import androidx.compose.material.icons.filled.Sync
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import io.github.musika.mobile.data.AppContainer
import io.github.musika.mobile.design.MusikaSpacing
import io.github.musika.mobile.sync.Pairing
import io.github.musika.mobile.sync.SecureStore
import io.github.musika.mobile.sync.SyncApi
import io.github.musika.mobile.sync.SyncRuntime
import io.github.musika.mobile.sync.SyncService
import io.github.musika.mobile.sync.formatBytes
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * The Sync tab: pair once (QR or typed address), then sync on demand with live
 * progress served by [SyncService].
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SyncScreen(
    container: AppContainer,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val pairing by container.secureStore.pairing.collectAsState()
    val sync by SyncRuntime.state.collectAsState()

    var manualUrl by rememberSaveable { mutableStateOf("") }
    var manualCode by rememberSaveable { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var lastSyncAt by remember { mutableStateOf(0.0) }
    var confirmUnpair by remember { mutableStateOf(false) }

    LaunchedEffect(pairing, sync.result) {
        lastSyncAt = container.repository.lastSyncAt()
    }

    val notificationPermission = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) {}

    fun pair(serverUrl: String, code: String) {
        val normalizedCode = Pairing.normalizeCode(code)
        if (normalizedCode == null) {
            error = "The code looks like ABCD-EFGH"
            return
        }
        val url = Pairing.normalizeServerUrl(serverUrl)
        if (url == null || !SyncApi.isAcceptableUrl(url)) {
            error = "Use the address shown on your computer, e.g. 192.168.1.20:8731 (or 127.0.0.1:8765 over USB)"
            return
        }
        busy = true
        error = null
        scope.launch {
            runCatching {
                withContext(Dispatchers.IO) {
                    SyncApi.ping(url)
                    SyncApi.pair(
                        serverUrl = url,
                        code = normalizedCode,
                        deviceName = "${Build.MANUFACTURER} ${Build.MODEL}".trim(),
                        deviceModel = Build.MODEL,
                        androidVersion = Build.VERSION.RELEASE,
                        appVersion = runCatching {
                            context.packageManager
                                .getPackageInfo(context.packageName, 0)
                                .versionName
                        }.getOrNull() ?: "unknown",
                    )
                }
            }.onSuccess { pairing ->
                container.secureStore.save(pairing)
                manualCode = ""
                manualUrl = ""
            }.onFailure {
                error = it.message ?: "Could not reach the computer"
            }
            busy = false
        }
    }

    val scanLauncher = rememberLauncherForActivityResult(ScanContract()) { result ->
        val raw = result.contents
        if (raw != null) {
            val payload = Pairing.parseUri(raw)
            if (payload == null) {
                error = "That QR code is not a Musika pairing code"
            } else {
                pair(payload.serverUrl, payload.code)
            }
        }
    }

    Column(modifier = modifier.fillMaxSize()) {
        TopAppBar(title = { Text("Sync") })
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = MusikaSpacing.screen),
            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
        ) {
            val currentPairing = pairing
            if (currentPairing == null) {
                Text(
                    "Pair with your computer",
                    style = MaterialTheme.typography.titleLarge,
                )
                Text(
                    "Open Musika on the computer, go to Devices, then choose Pair a " +
                        "phone (Wi-Fi) or Pair over USB. Scan the code, or type the " +
                        "address and code below. Nothing leaves your computer or the " +
                        "cable.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Button(
                    onClick = {
                        scanLauncher.launch(
                            ScanOptions()
                                .setPrompt("Scan the QR code in Musika on your computer")
                                .setBeepEnabled(false),
                        )
                    },
                    enabled = !busy,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Icon(Icons.Filled.QrCodeScanner, contentDescription = null)
                    Spacer(Modifier.size(MusikaSpacing.sm))
                    Text("Scan QR code")
                }
                Text(
                    "or type the address shown on the computer",
                    style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                OutlinedTextField(
                    value = manualUrl,
                    onValueChange = { manualUrl = it },
                    label = { Text("Address (host:port)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = manualCode,
                    onValueChange = { manualCode = it },
                    label = { Text("Pairing code") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                Button(
                    onClick = { pair(manualUrl, manualCode) },
                    enabled = !busy && manualUrl.isNotBlank() && manualCode.isNotBlank(),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text(if (busy) "Pairing…" else "Pair")
                }
                if (busy) {
                    LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                }
            } else {
                PairedCard(
                    pairing = currentPairing,
                    lastSyncAt = lastSyncAt,
                    freeBytes = container.storage.freeSpaceBytes(),
                    totalBytes = container.storage.root.totalSpace,
                )

                Spacer(Modifier.height(MusikaSpacing.xs))
                if (sync.running) {
                    Text(
                        "Syncing · ${sync.filesDone} of ${sync.filesTotal} songs · ${formatBytes(sync.bytes)}",
                        style = MaterialTheme.typography.titleSmall,
                    )
                    if (sync.filesTotal > 0) {
                        LinearProgressIndicator(
                            progress = { sync.filesDone.toFloat() / sync.filesTotal },
                            modifier = Modifier.fillMaxWidth(),
                        )
                    } else {
                        LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                    }
                    if (sync.current.isNotBlank()) {
                        Text(
                            sync.current,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    OutlinedButton(
                        onClick = { SyncService.cancel(context) },
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text("Cancel")
                    }
                } else {
                    Button(
                        onClick = {
                            if (Build.VERSION.SDK_INT >= 33) {
                                notificationPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
                            }
                            SyncService.start(context)
                        },
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Icon(Icons.Filled.Sync, contentDescription = null)
                        Spacer(Modifier.size(MusikaSpacing.sm))
                        Text("Sync now")
                    }
                }

                sync.result?.let { result ->
                    val text = when (result.status) {
                        "ok" -> "Synced: ${result.added} added, ${result.removed} removed, " +
                            "${formatBytes(result.downloadedBytes)} transferred"
                        "cancelled" -> "Sync cancelled: ${result.added} added so far"
                        else -> "Sync failed: ${result.error ?: "unknown error"}"
                    }
                    Text(
                        text,
                        style = MaterialTheme.typography.bodyMedium,
                        color = if (result.status == "ok") {
                            MaterialTheme.colorScheme.primary
                        } else {
                            MaterialTheme.colorScheme.error
                        },
                    )
                }

                Spacer(Modifier.height(MusikaSpacing.md))
                TextButton(
                    onClick = { confirmUnpair = true },
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text("Unpair this phone")
                }
            }

            error?.let {
                Text(
                    it,
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.error,
                )
            }
            Spacer(Modifier.height(MusikaSpacing.xxl))
        }
    }

    if (confirmUnpair) {
        androidx.compose.material3.AlertDialog(
            onDismissRequest = { confirmUnpair = false },
            title = { Text("Unpair this phone?") },
            text = {
                Text(
                    "The computer will forget this phone. Your downloaded music stays " +
                        "on the phone and nothing is deleted.",
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        confirmUnpair = false
                        container.secureStore.clear()
                        SyncRuntime.reset()
                    },
                ) { Text("Unpair") }
            },
            dismissButton = {
                TextButton(onClick = { confirmUnpair = false }) { Text("Keep paired") }
            },
        )
    }
}

@Composable
private fun PairedCard(
    pairing: SecureStore.Pairing,
    lastSyncAt: Double,
    freeBytes: Long,
    totalBytes: Long,
) {
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(
            modifier = Modifier.padding(MusikaSpacing.lg),
            verticalArrangement = Arrangement.spacedBy(MusikaSpacing.sm),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(MusikaSpacing.md),
            ) {
                Icon(
                    Icons.Filled.PhoneAndroid,
                    contentDescription = null,
                    modifier = Modifier.size(40.dp),
                )
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        pairing.serverName.ifBlank { "Your computer" },
                        style = MaterialTheme.typography.titleMedium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        pairing.serverUrl,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
            Text(
                "This phone · ${pairing.deviceId}",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Text(
                "Storage: ${formatBytes(freeBytes)} free of ${formatBytes(totalBytes)}",
                style = MaterialTheme.typography.bodyMedium,
            )
            Text(
                if (lastSyncAt > 0) {
                    "Last sync: " + DateUtils.getRelativeTimeSpanString(
                        (lastSyncAt * 1000).toLong(),
                    ).toString()
                } else {
                    "Not synced yet"
                },
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Text(
                "Works over Wi-Fi or the USB cable. If this address does not " +
                    "answer, the app tries the cable automatically.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}
