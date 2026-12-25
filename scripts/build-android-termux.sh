#!/usr/bin/env bash
# Build the Mobster ARM64 debug APK locally from Termux. No CI or artifact storage.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MODE="${1:-build}"
case "$MODE" in
  build|--check|--compile-only) ;;
  *) printf 'Usage: %s [--check|--compile-only|build]\n' "$0" >&2; exit 2 ;;
esac
[[ $# -le 1 ]] || { printf 'Unexpected arguments\n' >&2; exit 2; }

# Keep the full build transcript outside the repository so it can be uploaded
# without adding large logs to Git history.
command -v tee >/dev/null 2>&1 || {
  printf 'ERROR: Missing command: tee (install coreutils in Termux).\n' >&2
  exit 1
}
LOG_DIR="${MOBSTER_BUILD_LOG_DIR:-$HOME/Mobster-build-logs}"
mkdir -p "$LOG_DIR"
LOG_FILE="${MOBSTER_BUILD_LOG:-$LOG_DIR/mobster-termux-$(date +%Y%m%d-%H%M%S).log}"
exec > >(tee -a "$LOG_FILE") 2>&1
finish_build_log() {
  local status=$?
  printf "\nBuild script exit status: %s\nFull build log: %s\n" "$status" "$LOG_FILE"
  local candidate
  for candidate in "/storage/emulated/0/Download" "$HOME/storage/shared/Download"; do
    if [[ -d "$candidate" && -w "$candidate" ]]; then
      local copy="$candidate/$(basename "$LOG_FILE")"
      if cp "$LOG_FILE" "$copy"; then
        printf 'Copied build log to: %s\n' "$copy"
      fi
      break
    fi
  done
}
trap finish_build_log EXIT

fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || fail "Missing command: $1"; }

need java
need gradle
TARGET_PYTHON="${MOBSTER_PYTHON_VERSION:-3.11}"
case "$TARGET_PYTHON" in
  3.11|3.14) ;;
  *) fail "MOBSTER_PYTHON_VERSION must be 3.11 or 3.14" ;;
esac
PYTHON_BIN="${CHAQUOPY_HOST_PYTHON:-python$TARGET_PYTHON}"
if [[ -z "${CHAQUOPY_HOST_PYTHON:-}" ]] && ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN=python
fi
need "$PYTHON_BIN"
PYTHON_BIN="$(command -v "$PYTHON_BIN")"
need curl
need sha256sum

JAVA_VERSION="$(java -version 2>&1 | awk -F '"' '/version/ {print $2; exit}')"
JAVA_MAJOR="${JAVA_VERSION%%.*}"
if [[ "$JAVA_MAJOR" == "1" ]]; then JAVA_MAJOR="$(cut -d. -f2 <<<"$JAVA_VERSION")"; fi
[[ "$JAVA_MAJOR" =~ ^[0-9]+$ ]] || fail "Could not parse Java version: $JAVA_VERSION"
(( JAVA_MAJOR >= 17 )) || fail "Java 17 or newer is required; found $JAVA_VERSION"

PYTHON_VERSION="$("$PYTHON_BIN" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
[[ "$PYTHON_VERSION" == "$TARGET_PYTHON" ]] \
  || fail "Chaquopy requires matching host and target Python major/minor versions. Requested $TARGET_PYTHON, found $PYTHON_VERSION. Set MOBSTER_PYTHON_VERSION and CHAQUOPY_HOST_PYTHON accordingly."

SDK_ROOT="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
find_platform_37() {
  local root="$1" candidate
  for candidate in "$root"/platforms/android-37*; do
    if [[ -d "$candidate" && -s "$candidate/android.jar" ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}
if [[ -z "$SDK_ROOT" ]]; then
  for candidate in "$HOME/Android/Sdk" "$HOME/android-sdk" "${PREFIX:-/nonexistent}/opt/android-sdk" "${PREFIX:-/nonexistent}/share/android-sdk"; do
    if PLATFORM_DIR="$(find_platform_37 "$candidate")"; then SDK_ROOT="$candidate"; break; fi
  done
fi
[[ -n "$SDK_ROOT" && -d "$SDK_ROOT" ]] || fail "Set ANDROID_HOME or ANDROID_SDK_ROOT to your Android SDK directory."
PLATFORM_DIR="$(find_platform_37 "$SDK_ROOT")" || fail "Android SDK Platform 37 is missing. Expected android.jar under $SDK_ROOT/platforms/android-37* (for example android-37.0)."
export ANDROID_HOME="$SDK_ROOT"
export ANDROID_SDK_ROOT="$SDK_ROOT"

# Google Maven's bundled AAPT2 is a glibc x86-64 executable and cannot run
# directly in Android/Termux ARM64. Use the native Termux AAPT2 instead.
AAPT2_BIN="${ANDROID_AAPT2:-$(command -v aapt2 || true)}"
[[ -n "$AAPT2_BIN" && -x "$AAPT2_BIN" ]] || fail "Termux AAPT2 is missing. Install it with: pkg install aapt2"
"$AAPT2_BIN" version >/dev/null 2>&1 || fail "AAPT2 is not executable in this Termux environment: $AAPT2_BIN"

printf '\n== Mobster Termux review build ==\n'
printf 'Project: %s\nJava: %s\nPython: %s\nSDK: %s\nPlatform: %s\nAAPT2: %s\nLog: %s\n' "$ROOT" "$JAVA_VERSION" "$PYTHON_VERSION" "$SDK_ROOT" "$PLATFORM_DIR" "$AAPT2_BIN" "$LOG_FILE"
gradle --version

# Check signing tooling before spending time on a complete APK build.
APKSIGNER="$(command -v apksigner || true)"
if [[ -z "$APKSIGNER" ]]; then
  for candidate in "$SDK_ROOT"/build-tools/*/apksigner; do
    if [[ -x "$candidate" ]]; then APKSIGNER="$candidate"; fi
  done
fi
OWNER_KEYSTORE="${MOBSTER_OWNER_KEYSTORE:-$HOME/mobster-signing/mobster.p12}"
OWNER_KEY_ALIAS="${MOBSTER_OWNER_KEY_ALIAS:-mobster}"
if [[ "$MODE" == "build" ]]; then
  [[ -n "$APKSIGNER" ]] || fail "apksigner is missing (install apksigner in Termux)."
  if [[ -n "${MOBSTER_OWNER_KEYSTORE:-}" && ! -r "$OWNER_KEYSTORE" ]]; then
    fail "Explicit owner keystore is not readable. No APK build started."
  fi
  if [[ ! -r "$OWNER_KEYSTORE" ]]; then
    printf '%s\n' 'No local owner keystore found. Only an already-authorized APK signer or a deliberate guest build can pass the final verification.'
  fi
fi

# Forward explicitly provided public API origins; never guess them from DNS
# or the peer directory. Otherwise preserve existing Gradle properties.
GRADLE_ARGS=(--no-daemon --stacktrace --warning-mode all "-Pandroid.aapt2FromMavenOverride=$AAPT2_BIN"
  "-PMOBSTER_PYTHON_VERSION=$TARGET_PYTHON" "-PMOBSTER_BUILD_PYTHON=$PYTHON_BIN")
for key in MOBSTER_ACCOUNT_API_URL MOBSTER_SEARCH_API_BASE_URL; do
  value="${!key:-}"
  if [[ -n "$value" ]]; then
    [[ "$value" =~ ^https://[A-Za-z0-9.-]+(:[0-9]+)?/?$ ]] || fail "$key must be an HTTPS origin."
    GRADLE_ARGS+=("-P$key=$value")
    printf '%s: explicitly configured\n' "$key"
  else
    printf '%s: not set in environment (existing Gradle property may apply)\n' "$key"
  fi
done
# The reliance hostname may be separate from the account API.
if [[ -n "${MOBSTER_PASSKEY_RP_ID:-}" ]]; then
  [[ "$MOBSTER_PASSKEY_RP_ID" =~ ^[A-Za-z0-9.-]+$ ]] || fail "Invalid MOBSTER_PASSKEY_RP_ID."
  GRADLE_ARGS+=("-PMOBSTER_PASSKEY_RP_ID=$MOBSTER_PASSKEY_RP_ID")
fi
if [[ "$MODE" == "--check" ]]; then
  printf 'Local toolchain preflight finished. No project build, dependency download, or APK produced.\n'
  exit 0
fi

"${PYTHON_BIN}" "$ROOT/scripts/prepare-firebase-config.py"

# Chaquopy's yt-dlp Android runtime expects the pinned ARM64 QuickJS shared library.
QUICKJS_DIR="$ROOT/app/src/main/jniLibs/arm64-v8a"
QUICKJS_LIB="$QUICKJS_DIR/libqjs.so"
if [[ ! -s "$QUICKJS_LIB" ]]; then
  mkdir -p "$QUICKJS_DIR"
  QUICKJS_BASE="https://raw.githubusercontent.com/yausername/youtubedl-android/d725d5c9a18c3a99a13ee0308bf78275dc310760/library/src/main/jniLibs"
  printf '\nDownloading pinned ARM64 QuickJS runtime...\n'
  curl --fail --location --retry 3 "$QUICKJS_BASE/arm64-v8a/libqjs.so" -o "$QUICKJS_LIB"
fi
[[ -s "$QUICKJS_LIB" ]] || fail "QuickJS runtime is missing or empty."
"$PYTHON_BIN" - "$QUICKJS_LIB" <<'PY'
import pathlib, struct, sys
p = pathlib.Path(sys.argv[1])
b = p.read_bytes()[:20]
if len(b) < 20 or b[:4] != b"\x7fELF":
    raise SystemExit("QuickJS file is not a valid ELF shared library")
endian = "<" if b[5] == 1 else ">" if b[5] == 2 else None
if endian is None or struct.unpack(endian + "H", b[18:20])[0] != 183:
    raise SystemExit("QuickJS library is not an AArch64 (arm64-v8a) ELF binary")
print("QuickJS ELF architecture: AArch64")
PY

if [[ "$MODE" == "--compile-only" ]]; then
  printf '\nCompiling debug Kotlin sources (no APK assembly or tests)...\n'
  gradle "${GRADLE_ARGS[@]}" :app:compileDebugKotlin
  exit 0
fi

printf '\nBuilding debug APK (no test suites are run)...\n'
gradle "${GRADLE_ARGS[@]}" :app:assembleDebug

APK="$ROOT/app/build/outputs/apk/debug/app-debug.apk"
[[ -s "$APK" ]] || fail "Gradle finished without producing $APK"

if [[ -r "$OWNER_KEYSTORE" ]]; then
  printf '\nSigning with the owner-held local key (password entered locally)...\n'
  OWNER_SIGN_DIR="$(mktemp -d "$ROOT/app/build/outputs/apk/debug/owner-signing.XXXXXX")"
  OWNER_APK="$OWNER_SIGN_DIR/Mobster-owner-signed.apk"
  # Signing replaces the Gradle debug signature. Never provide a password via
  # command-line arguments, environment variables, a log, or a remote service.
  "$APKSIGNER" sign --ks "$OWNER_KEYSTORE" --ks-key-alias "$OWNER_KEY_ALIAS" --out "$OWNER_APK" "$APK"
  [[ -s "$OWNER_APK" ]] || fail "Owner signing did not produce an APK."
  APK="$OWNER_APK"
fi

printf '\nVerifying APK signature...\n'
"$APKSIGNER" verify --verbose --print-certs "$APK"

printf '\nVerifying passkey association against the actual signed APK...\n'
CONFIG="$ROOT/app/build/generated/source/buildConfig/debug/com/inzyhere/universalvideoextractor/BuildConfig.java"
[[ -s "$CONFIG" ]] || fail "Compiled BuildConfig missing; cannot verify the passkey RP."
"$PYTHON_BIN" "$ROOT/scripts/verify-passkey-apk.py" --apk "$APK" \
  --apksigner "$APKSIGNER" --aapt2 "$AAPT2_BIN" --build-config "$CONFIG"


printf '\nAPK SHA-256: '
sha256sum "$APK"

DEST_DIR=""
for candidate in "/storage/emulated/0/Download" "$HOME/storage/shared/Download"; do
  if [[ -d "$candidate" && -w "$candidate" ]]; then DEST_DIR="$candidate"; break; fi
done
if [[ -n "$DEST_DIR" ]]; then
  if [[ -r "$OWNER_KEYSTORE" ]]; then
    DEST="$DEST_DIR/Mobster-owner-signed.apk"
  else
    DEST="$DEST_DIR/Mobster-Android-Review-ARM64-debug.apk"
  fi
  cp "$APK" "$DEST"
  printf '\nCopied APK to: %s\n' "$DEST"
else
  printf '\nAPK is ready at: %s\n' "$APK"
  printf 'If you want it in Android Downloads, grant Termux storage access with termux-setup-storage and rerun this script.\n'
fi

printf '\nBuild completed. This is a debug review APK, not a Play Store release.\n'
