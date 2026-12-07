#!/usr/bin/env bash
# Sourceable Android toolchain environment for the Musika mobile app.
#
#   source scripts/android-env.sh
#
# Values already set in the environment win, so CI and other machines can
# override them. Run `bash scripts/android-env.sh --check` (or the script
# directly) to print a report of what is missing without changing your shell.

_musika_repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

export JAVA_HOME="${JAVA_HOME:-$HOME/opt/jdk-21}"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/Sdk}"
export ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-$ANDROID_HOME}"

case ":$PATH:" in
    *":$JAVA_HOME/bin:"*) ;;
    *) export PATH="$JAVA_HOME/bin:$PATH" ;;
esac
case ":$PATH:" in
    *":$ANDROID_HOME/platform-tools:"*) ;;
    *) export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH" ;;
esac

_musika_android_missing=()

if [ ! -x "$JAVA_HOME/bin/java" ]; then
    _musika_android_missing+=("JDK not found at JAVA_HOME=$JAVA_HOME (expected $HOME/opt/jdk-21)")
else
    _musika_java_version="$("$JAVA_HOME/bin/java" -version 2>&1 | head -n 1)"
    case "$_musika_java_version" in
        *\"21.*) ;;
        *) _musika_android_missing+=("JDK 21 expected at JAVA_HOME=$JAVA_HOME, got: $_musika_java_version") ;;
    esac
fi

if [ ! -d "$ANDROID_HOME" ]; then
    _musika_android_missing+=("Android SDK not found at ANDROID_HOME=$ANDROID_HOME (expected $HOME/Android/Sdk)")
else
    [ -d "$ANDROID_HOME/platforms/android-36" ] ||
        _musika_android_missing+=("SDK platform 36 missing (sdkmanager 'platforms;android-36')")
    [ -d "$ANDROID_HOME/build-tools/36.0.0" ] ||
        _musika_android_missing+=("SDK build-tools 36.0.0 missing (sdkmanager 'build-tools;36.0.0')")
    [ -d "$ANDROID_HOME/platform-tools" ] ||
        _musika_android_missing+=("SDK platform-tools missing (adb will not be on PATH)")
    [ -f "$ANDROID_HOME/licenses/android-sdk-license" ] ||
        _musika_android_missing+=("SDK licences not accepted (run: sdkmanager --licenses)")
fi

if [ ! -x "$_musika_repo_root/mobile/gradlew" ]; then
    _musika_android_missing+=("Gradle wrapper missing or not executable: mobile/gradlew")
fi

_musika_print_android_env() {
    echo "JAVA_HOME=$JAVA_HOME"
    echo "ANDROID_HOME=$ANDROID_HOME"
    echo "ANDROID_SDK_ROOT=$ANDROID_SDK_ROOT"
    if [ "${#_musika_android_missing[@]}" -eq 0 ]; then
        echo "Android toolchain: OK"
    else
        echo "Android toolchain: ${#_musika_android_missing[@]} problem(s)"
        for _musika_issue in "${_musika_android_missing[@]}"; do
            echo "  - $_musika_issue"
        done
    fi
}

# Only run the report when executed directly (or asked with --check); sourcing
# this file should stay quiet for scripts that just want the exports.
if [ "${BASH_SOURCE[0]}" = "$0" ] || [ "${1:-}" = "--check" ]; then
    _musika_print_android_env
    if [ "${BASH_SOURCE[0]}" = "$0" ] && [ "${#_musika_android_missing[@]}" -ne 0 ]; then
        exit 1
    fi
fi

unset _musika_repo_root _musika_issue
