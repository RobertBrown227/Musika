# Building Musika Mobile

The Android app lives in `mobile/`. Toolchain used for 1.6 on this machine:

| Component | Version | Location |
|---|---|---|
| JDK | Temurin 21.0.13 | `~/opt/jdk-21` |
| Gradle | 8.13 (wrapper committed) | `mobile/gradlew` |
| Android SDK | platform 36, build-tools 36.0.0 | `~/Android/Sdk` |
| platform-tools | 37.0.3 (adb) | `~/Android/Sdk/platform-tools` |
| Emulator | 37.3.10 + API 35 google_apis x86_64 | `~/Android/Sdk` |
| AGP / Kotlin | 8.11.1 / 2.1.21 | `mobile/gradle/libs.versions.toml` |
| Compose BOM | 2025.06.01 | same |

## Environment

```bash
source scripts/android-env.sh      # exports JAVA_HOME, ANDROID_HOME and PATH
source scripts/android-env.sh --check   # prints what is missing, if anything
```

## Debug build and install over adb

```bash
bash scripts/build-android.sh debug
# APK: mobile/app/build/outputs/apk/debug/app-debug.apk (signed with the debug key)

adb devices                      # with USB debugging on, or an emulator running
adb install -r mobile/app/build/outputs/apk/debug/app-debug.apk
adb shell am start -n io.github.musika.mobile/.MainActivity
```

The debug APK is signed with the local debug keystore, so it installs without
any release secret.

## Syncing over USB

With USB debugging on and the phone plugged in, the desktop can bridge its sync
server over the cable with `adb reverse`:

1. Desktop → **Devices** → **Pair over USB**. It finds the phone with
   `adb devices -l`, starts the sync server on a stable port (persisted as
   `sync_port`) and runs `adb reverse tcp:PORT tcp:PORT`.
2. Scan the QR code shown (it contains `http://127.0.0.1:PORT`) or type that URL
   and the code in the phone's Sync tab.
3. Keep the cable plugged in while syncing. The tunnel is re-opened quietly on
   the next launch whenever a phone is paired, and the phone falls back to
   `127.0.0.1:<port>` when its saved Wi-Fi address does not answer — so an
   existing Wi-Fi pairing also works over the cable, with no re-pairing.

`adb` is looked up from `adb_path` in `config.json`, `MUSIKA_ADB`,
`ANDROID_HOME`/`ANDROID_SDK_ROOT`, `~/Android/Sdk/platform-tools/adb`, then
`PATH`. No phone-side change is needed.

## Release build and signing

```bash
export MUSIKA_KEYSTORE=/path/to/release.keystore
export MUSIKA_KEY_ALIAS=musika
export MUSIKA_KEYSTORE_PASSWORD=...
export MUSIKA_KEY_PASSWORD=...
bash scripts/build-android.sh release
# APK: mobile/app/build/outputs/apk/release/app-release.apk
```

Without those variables the release task still runs (R8 + shrinking) but
produces `app-release-unsigned.apk`. **An unsigned APK cannot be installed
with `adb install`** — Android requires a signature. Use the debug APK for
testing, or sign the release APK:

```bash
apksigner sign --ks "$MUSIKA_KEYSTORE" --out app-release.apk app-release-unsigned.apk
```

Never commit a keystore or its passwords; `mobile/.gitignore` excludes them.

## Emulator

```bash
source scripts/android-env.sh
echo no | avdmanager create avd -n musika-test \
  -k "system-images;android-35;google_apis;x86_64" -d pixel_6 --force
emulator -avd musika-test -no-window -no-audio -no-boot-anim \
  -gpu swiftshader_indirect -no-snapshot
adb wait-for-device
```

## Tests

```bash
cd mobile
./gradlew :app:testDebugUnitTest          # JVM: queue, storage, protocol, report, lyrics
./gradlew :app:connectedDebugAndroidTest  # needs a device/emulator: Room DAOs, playback smoke
```

## CI

`.github/workflows/android.yml` builds the debug APK on every push (JDK 21,
SDK 36, Gradle cache, APK artifact) and builds a signed release only on a tag
when the four signing secrets exist.
