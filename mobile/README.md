# Musika for Android

Android client for Musika (see `docs/plan-1.6.md` §6.4). The app is a local
library and player: files live in app-managed storage under
`getExternalFilesDir(DIRECTORY_MUSIC)/Musika/`, Room is the index, and sync
with the desktop app is a foreground service.

This directory also holds the build contract for W3–W5: every dependency those
tickets need is already declared here, so feature work does not have to touch
Gradle files.

## Pinned toolchain

| Component | Version |
|---|---|
| JDK (build) | Temurin 21.0.13.1+2 LTS (`$HOME/opt/jdk-21`) |
| Java / Kotlin target | 17 |
| Gradle | 8.13 (wrapper) |
| Android Gradle Plugin | 8.11.1 |
| Kotlin | 2.1.21 |
| KSP | 2.1.21-2.0.2 |
| Compose Compiler | Kotlin Compose plugin 2.1.21 |
| Compose BOM | 2025.06.01 (Compose UI 1.8.3, Material 3 1.3.2) |
| compileSdk / targetSdk | 36 |
| minSdk | 26 |
| Android SDK build-tools | 36.0.0 |
| applicationId | `io.github.musika.mobile` |

Gradle 8.13 is the minimum supported by AGP 8.11.1. The JDK runs the build with
release 17 (`compileOptions` + `jvmTarget`), so the app installs on API 26+.

### Libraries (declared in `gradle/libs.versions.toml`)

| Area | Artifact | Version |
|---|---|---|
| Core | `androidx.core:core-ktx` | 1.16.0 |
| Core | `androidx.core:core-splashscreen` | 1.0.1 |
| Lifecycle | `lifecycle-runtime-ktx`, `runtime-compose`, `viewmodel-compose` | 2.9.1 |
| Activity | `androidx.activity:activity-compose` | 1.10.1 |
| Compose | BOM `2025.06.01`, Material 3, `material-icons-extended` | BOM |
| Navigation | `androidx.navigation:navigation-compose` | 2.9.0 |
| Room | `room-runtime`, `room-ktx`, `room-testing`; compiler via KSP | 2.7.1 |
| Media3 | `media3-exoplayer`, `media3-session`, `media3-common` | 1.7.1 |
| Paging | `paging-runtime`, `paging-compose` | 3.3.6 |
| DataStore | `androidx.datastore:datastore-preferences` | 1.1.7 |
| Security | `androidx.security:security-crypto` | 1.1.0-alpha06 |
| Images | `io.coil-kt:coil-compose` (Coil 2.x) | 2.7.0 |
| HTTP | `com.squareup.okhttp3:okhttp` | 4.12.0 |
| JSON | `kotlinx-serialization-json` (+ Kotlin serialization plugin) | 1.8.1 |
| QR | `com.journeyapps:zxing-android-embedded` | 4.3.0 |
| Tests | JUnit 4, `androidx.test.ext:junit` 1.2.1, Espresso 3.6.1, Compose UI test | — |

`androidx.security:security-crypto` 1.1.0-alpha06 is the current release of that
library; it is only there for encrypted pairing-token storage. If it turns out to
be flaky on API 33+, use the Android Keystore directly — `MusikaApp` can hold a
small helper that wraps an `AES/GCM` key from `AndroidKeyStore` and drop the
dependency. Nothing else in the project depends on it.

Room's schema export directory is `app/schemas/` (via the KSP
`room.schemaLocation` argument). Commit schemas when entities land so
migrations can be tested.

## Prerequisites

The build machine used for local verification has:

- JDK 21 at `~/opt/jdk-21` (Temurin 21.0.13.1+2)
- Gradle 8.13 unpacked at `~/opt/gradle-8.13` (optional — the wrapper is
  committed and is what the scripts use)
- Android SDK at `~/Android/Sdk` with:
  - `platforms;android-36`
  - `build-tools;36.0.0`
  - `platform-tools` (adb)

Install missing SDK packages without Android Studio:

```bash
export ANDROID_HOME=$HOME/Android/Sdk
export PATH=$HOME/Android/Sdk/cmdline-tools/latest/bin:$PATH
sdkmanager --install "platforms;android-36" "build-tools;36.0.0" "platform-tools"
yes | sdkmanager --licenses
```

## Environment

`scripts/android-env.sh` exports everything the build needs and reports what is
missing:

```bash
source scripts/android-env.sh          # quiet, sets JAVA_HOME/ANDROID_HOME/PATH
bash scripts/android-env.sh --check    # prints the toolchain report
```

It defaults to `$HOME/opt/jdk-21` and `$HOME/Android/Sdk` and respects values
already set in the environment. Equivalent manual setup:

```bash
export JAVA_HOME=$HOME/opt/jdk-21
export ANDROID_HOME=$HOME/Android/Sdk
export ANDROID_SDK_ROOT=$ANDROID_HOME
export PATH=$JAVA_HOME/bin:$HOME/opt/gradle-8.13/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH
```

No `local.properties` is needed when `ANDROID_HOME` is set; if you use one it is
git-ignored.

## Build

```bash
bash scripts/build-android.sh debug
bash scripts/build-android.sh release
```

Each sources the env script, runs the Gradle task and prints the APK path and
SHA-256. Direct Gradle equivalents:

```bash
cd mobile
./gradlew :app:assembleDebug
./gradlew :app:assembleRelease
```

Artifacts:

- Debug: `mobile/app/build/outputs/apk/debug/app-debug.apk`
- Release (signed): `mobile/app/build/outputs/apk/release/app-release.apk`
- Release (no signing env): `mobile/app/build/outputs/apk/release/app-release-unsigned.apk`

Install the debug build on a connected device:

```bash
adb install -r mobile/app/build/outputs/apk/debug/app-debug.apk
```

The debug build uses `applicationIdSuffix = ".debug"` and
`versionNameSuffix = "-debug"`, so it can sit next to a release install.

## Release signing (environment only)

The release build reads four environment variables. The keystore is never
committed and there is no fallback to a checked-in key:

| Variable | Meaning |
|---|---|
| `MUSIKA_KEYSTORE` | absolute path to the `.jks`/`.keystore` file |
| `MUSIKA_KEY_ALIAS` | key alias inside the keystore |
| `MUSIKA_KEYSTORE_PASSWORD` | keystore password |
| `MUSIKA_KEY_PASSWORD` | key password |

```bash
export MUSIKA_KEYSTORE=$HOME/.android-keys/musika-release.jks
export MUSIKA_KEY_ALIAS=musika
read -rsp 'Keystore password: ' MUSIKA_KEYSTORE_PASSWORD; echo
read -rsp 'Key password: ' MUSIKA_KEY_PASSWORD; echo
bash scripts/build-android.sh release
```

If any variable is missing, Gradle logs a warning and produces an **unsigned**
APK instead of failing. Verify a signed build:

```bash
$ANDROID_HOME/build-tools/36.0.0/apksigner verify --print-certs \
  mobile/app/build/outputs/apk/release/app-release.apk
```

`versionCode` is 1 and `versionName` is `0.1.0` until T5.4 sets the 1.6 values.

Release builds enable R8 (`isMinifyEnabled`) and resource shrinking
(`isShrinkResources`); rules live in `mobile/app/proguard-rules.pro` and keep
Room, Media3, kotlinx.serialization, OkHttp, Coil and ZXing entry points.

## CI

`.github/workflows/android.yml`:

- **Debug job** — every push/PR touching `mobile/**` or the Android scripts:
  JDK 21 (Temurin), `android-actions/setup-android`, installs platform 36 and
  build-tools 36.0.0, Gradle cache via `gradle/actions/setup-gradle`, runs
  `:app:assembleDebug`, uploads `musika-android-debug`.
- **Release job** — tags only, and only builds when all four signing secrets
  exist. The keystore is stored as base64 in
  `secrets.MUSIKA_KEYSTORE_BASE64` and decoded to `$RUNNER_TEMP` at build time;
  nothing is committed.

Secrets required for tagged releases:

| Secret | Value |
|---|---|
| `MUSIKA_KEYSTORE_BASE64` | `base64 -w0 release.jks` |
| `MUSIKA_KEY_ALIAS` | key alias |
| `MUSIKA_KEYSTORE_PASSWORD` | keystore password |
| `MUSIKA_KEY_PASSWORD` | key password |

If they are absent the release job logs a notice and skips the build; tags still
produce the debug artifact from the debug job.

## Layout

```text
mobile/
  settings.gradle.kts
  build.gradle.kts
  gradle.properties
  gradle/libs.versions.toml
  gradlew, gradlew.bat, gradle/wrapper/
  app/
    build.gradle.kts
    proguard-rules.pro
    src/main/AndroidManifest.xml
    src/main/java/io/github/musika/mobile/
      MainActivity.kt
      ui/theme/Theme.kt              # Material 3 + dynamic colour
      ui/components/AlbumArtTestCard.kt
    src/main/res/                    # label + day/night window theme
scripts/
  android-env.sh                     # sourceable JAVA_HOME/ANDROID_HOME/PATH
  build-android.sh                   # debug/release wrapper + APK sha256
```

`data/`, `sync/`, `playback/` and `design/` arrive in W3. Their Gradle
dependencies are already wired.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `SDK location not found` | `export ANDROID_HOME=$HOME/Android/Sdk` or add `sdk.dir` to `mobile/local.properties`. |
| `Unsupported class file major version` / Kotlin daemon crash | The build needs JDK 21 to *run* Gradle; check `java -version` after sourcing the env script. |
| `Failed to install the following SDK components` | Run `sdkmanager --licenses` and accept; reinstall platform 36 / build-tools 36.0.0. |
| `Could not find com.google.devtools.ksp:...` | The KSP version must match Kotlin exactly (`2.1.21-2.0.2`). `google()` + `mavenCentral()` are both declared in `settings.gradle.kts`. |
| `Room schema export directory is not provided` | Keep the `ksp { arg("room.schemaLocation", ...) }` block in `app/build.gradle.kts`; schemas land in `mobile/app/schemas`. |
| R8 errors on release | Add the failing class to `proguard-rules.pro`; do not disable minification. `./gradlew :app:assembleRelease` prints the full R8 report. |
| Release APK is `app-release-unsigned.apk` | One or more `MUSIKA_*` signing variables is unset — see the warning in the Gradle output. |
| Gradle out-of-memory | `gradle.properties` sets `-Xmx2048m`; CI overrides to 3g. Raise locally with `GRADLE_OPTS`. |
| Stale build after a dependency change | `./gradlew --stop && ./gradlew :app:clean :app:assembleDebug`. |
