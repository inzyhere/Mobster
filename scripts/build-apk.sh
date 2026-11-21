#!/usr/bin/env bash
# One-command Mobster debug APK build for GitHub Codespaces.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

LOG_DIR="$ROOT/build-logs"
mkdir -p "$LOG_DIR"
STAMP="$(date -u +%Y%m%d-%H%M%S)"
LOG_FILE="$LOG_DIR/build-$STAMP.log"
exec > >(tee -a "$LOG_FILE") 2>&1

fail() {
  echo
  echo "BUILD FAILED: $*"
  echo "Full log: $LOG_FILE"
  exit 1
}
trap 'status=$?; if [[ $status -ne 0 ]]; then echo; echo "Build stopped (exit $status). See $LOG_FILE"; fi' EXIT

echo "=== Mobster APK build ==="
echo "Workspace: $ROOT"
echo "Started: $(date -u '+%Y-%m-%d %H:%M:%S UTC')"

# Resolve Android SDK without requiring users to edit shell profiles.
SDK_DIR="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
if [[ -z "$SDK_DIR" && -f "$ROOT/local.properties" ]]; then
  SDK_DIR="$(sed -n 's/^sdk.dir=//p' "$ROOT/local.properties" | head -n 1)"
fi
if [[ -z "$SDK_DIR" ]]; then
  for candidate in "$HOME/android-sdk" "$HOME/Android/Sdk" /usr/lib/android-sdk; do
    if [[ -d "$candidate/platform-tools" || -d "$candidate/platforms" ]]; then
      SDK_DIR="$candidate"
      break
    fi
  done
fi
[[ -n "$SDK_DIR" && -d "$SDK_DIR" ]] || fail "Android SDK not found. Set ANDROID_HOME to the SDK directory."
export ANDROID_HOME="$SDK_DIR"
export ANDROID_SDK_ROOT="$SDK_DIR"
export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"
printf 'sdk.dir=%s\n' "$ANDROID_HOME" > "$ROOT/local.properties"
echo "Android SDK: $ANDROID_HOME"

[[ -d "$ANDROID_HOME/platforms" ]] || fail "No Android platforms installed under $ANDROID_HOME/platforms"
[[ -d "$ANDROID_HOME/build-tools" ]] || fail "No Android build-tools installed under $ANDROID_HOME/build-tools"

echo
echo "=== Toolchain ==="
java -version
gradle --version
python3 --version

echo
echo "=== Python syntax checks ==="
PY_FILES=(
  app/src/main/python/ytdlp_bridge.py
  app/src/main/python/extractor_locator.py
  app/src/main/python/feed_bridge.py
  app/src/main/python/recommendation_engine.py
)
python3 -m py_compile "${PY_FILES[@]}" || fail "Python syntax check failed"

echo
echo "=== Python unit tests ==="
if [[ -d tests ]]; then
  PYTHONPATH="$ROOT/app/src/main/python${PYTHONPATH:+:$PYTHONPATH}" python3 -m unittest discover -s tests -v || fail "Python unit tests failed"
else
  echo "No tests directory found; skipping unit tests."
fi

echo
echo "=== Android debug APK build ==="
gradle :app:assembleDebug --no-daemon --max-workers=2 --info --stacktrace || fail "Gradle assembleDebug failed"

APK="$ROOT/app/build/outputs/apk/debug/app-debug.apk"
[[ -s "$APK" ]] || fail "Gradle completed but APK was not found at $APK"

echo
echo "=== BUILD SUCCESS ==="
ls -lh "$APK"
sha256sum "$APK"
echo "APK: $APK"
echo "Log: $LOG_FILE"
