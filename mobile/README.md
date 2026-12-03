# Musika for Android

Android client for Musika (see `docs/plan-1.6.md` §6.4). This is the **T0.2
toolchain proof**: a minimal Compose app that renders a purely local
vector album-art card. No network, no sync code, no Room yet.

## Pinned toolchain

| Component | Version |
|---|---|
| JDK (build) | Temurin 21.0.13.1+2 LTS (`$HOME/opt/jdk-21`) |
| Gradle | 8.13 (wrapper) |
| Android Gradle Plugin | 8.11.1 |
| Kotlin | 2.1.21 |
| Compose Compiler | Kotlin Compose plugin 2.1.21 |
| Compose BOM | 2025.06.01 (Compose UI 1.8.3, Material 3 1.3.2) |
| activity-compose | 1.10.1 |
| core-ktx | 1.16.0 |
| lifecycle-runtime-ktx | 2.9.1 |
| compileSdk / targetSdk | 36 |
| minSdk | 26 |
| Java / Kotlin target | 17 |
| Android SDK build-tools | 36.0.0 |
| Android SDK platform-tools | 37.0.3 |
| applicationId | `io.github.musika.mobile` |

Gradle 8.13 is the minimum supported by AGP 8.11.1. The JDK compiles with
release 17 (`compileOptions` + `jvmTarget`), so the app runs on API 26+.

## Build

```bash
export JAVA_HOME=$HOME/opt/jdk-21
export ANDROID_HOME=$HOME/Android/Sdk
export ANDROID_SDK_ROOT=$ANDROID_HOME
export PATH=$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH

cd mobile
./gradlew :app:assembleDebug
ls app/build/outputs/apk/debug/       # app-debug.apk
```

`ANDROID_HOME` (or a `local.properties` with `sdk.dir`) must point at an SDK
install containing platform 36 and build-tools 36.0.0. `local.properties` is
git-ignored.

Check the built package:

```bash
$ANDROID_HOME/build-tools/36.0.0/aapt2 dump badging \
  app/build/outputs/apk/debug/app-debug.apk
```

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
    src/main/AndroidManifest.xml
    src/main/java/io/github/musika/mobile/
      MainActivity.kt
      ui/theme/Theme.kt              # Material 3 + dynamic colour
      ui/components/AlbumArtTestCard.kt
    src/main/res/                    # label + day/night window theme
```

`ui/`, `data/`, `sync/`, `playback/` and `design/` grow in W3+; only `ui/` and
`MainActivity.kt` exist today.
