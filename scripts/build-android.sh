#!/usr/bin/env bash
# Build the Musika Android APK.
#
#   bash scripts/build-android.sh debug
#   bash scripts/build-android.sh release      # signs only when env vars are set
#
# Sources scripts/android-env.sh, then runs assembleDebug/assembleRelease and
# prints the APK path plus its SHA-256.
set -euo pipefail

_repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/android-env.sh
source "$_repo_root/scripts/android-env.sh"

_build_type="${1:-debug}"
case "$_build_type" in
    debug|release) ;;
    *)
        echo "usage: bash scripts/build-android.sh [debug|release]" >&2
        exit 2
        ;;
esac

if [ "${#_musika_android_missing[@]}" -ne 0 ]; then
    echo "Android toolchain is incomplete:" >&2
    for _issue in "${_musika_android_missing[@]}"; do
        echo "  - $_issue" >&2
    done
    exit 1
fi

cd "$_repo_root/mobile"

if [ "$_build_type" = "release" ]; then
    # assembleRelease never fails just because signing is absent: the Gradle
    # script falls back to an unsigned APK and logs a warning.
    _task=":app:assembleRelease"
    _apk_dir="app/build/outputs/apk/release"
else
    _task=":app:assembleDebug"
    _apk_dir="app/build/outputs/apk/debug"
fi

./gradlew "$_task"

_apk="$(find "$_apk_dir" -maxdepth 1 -type f -name '*.apk' -print -quit)"
if [ -z "$_apk" ]; then
    echo "Build finished but no APK was found under mobile/$_apk_dir" >&2
    exit 1
fi

echo
echo "APK:    $PWD/$_apk"
echo "SHA256: $(sha256sum "$_apk" | cut -d' ' -f1)"
if [ "$_build_type" = "release" ] && [ ! -f "app/build/outputs/apk/release/app-release.apk" ]; then
    echo "Note:   unsigned release (set MUSIKA_* keystore env vars to sign)."
fi
