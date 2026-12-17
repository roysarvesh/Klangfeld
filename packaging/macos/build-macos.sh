#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:-3.0.0}"
VERSION="${VERSION#v}"
ARCH_RAW="$(uname -m)"
if [ "${ARCH_RAW}" = "arm64" ] || [ "${ARCH_RAW}" = "aarch64" ]; then
  ARCH="arm64"
else
  ARCH="x64"
fi

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
STAGE="${ROOT}/dist/macos-${ARCH}"
APP="${STAGE}/Klangfeld.app"

rm -rf "${STAGE}"
mkdir -p "${APP}/Contents/MacOS" "${APP}/Contents/Resources/klangfeld" "${STAGE}/LaunchAgents"

cp -r "${ROOT}/klangfeld" "${APP}/Contents/Resources/klangfeld/"
cp -r "${ROOT}/electron" "${APP}/Contents/Resources/klangfeld/ui"
cp "${ROOT}/electron/tray.png" "${APP}/Contents/Resources/tray.png"
cp "${ROOT}/packaging/launchd/com.klangfeld.daemon.plist" "${STAGE}/LaunchAgents/"

cat > "${APP}/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Klangfeld</string>
  <key>CFBundleIdentifier</key><string>com.klangfeld.app</string>
  <key>CFBundleVersion</key><string>${VERSION}</string>
  <key>CFBundleShortVersionString</key><string>${VERSION}</string>
  <key>CFBundleExecutable</key><string>klangfeld</string>
</dict>
</plist>
EOF

cat > "${APP}/Contents/MacOS/klangfeld" <<'EOF'
#!/usr/bin/env bash
RES="$(cd "$(dirname "$0")/../Resources/klangfeld" && pwd)"
export PYTHONPATH="${RES}:${PYTHONPATH:-}"
if [ "${1:-}" = "daemon" ]; then
  shift
  exec python3 -m klangfeld.daemon "$@"
fi
exec python3 -m klangfeld.cli "$@"
EOF
chmod +x "${APP}/Contents/MacOS/klangfeld"

mkdir -p "${STAGE}/bin"
cat > "${STAGE}/bin/klangfeld-d" <<'EOF'
#!/usr/bin/env bash
DIR="$(cd "$(dirname "$0")/.." && pwd)"
export PYTHONPATH="${DIR}/Klangfeld.app/Contents/Resources/klangfeld:${PYTHONPATH:-}"
exec python3 -m klangfeld.daemon "$@"
EOF
cat > "${STAGE}/bin/klangfeld-ctl" <<'EOF'
#!/usr/bin/env bash
DIR="$(cd "$(dirname "$0")/.." && pwd)"
export PYTHONPATH="${DIR}/Klangfeld.app/Contents/Resources/klangfeld:${PYTHONPATH:-}"
exec python3 -m klangfeld.cli "$@"
EOF
chmod +x "${STAGE}/bin/klangfeld-d" "${STAGE}/bin/klangfeld-ctl"

tar -czf "${ROOT}/dist/Klangfeld-${VERSION}-macos-${ARCH}.tar.gz" -C "${STAGE}" .
cp "${ROOT}/dist/Klangfeld-${VERSION}-macos-${ARCH}.tar.gz" "${ROOT}/dist/klangfeld-macos-${ARCH}.tar.gz"
echo "Built ${ROOT}/dist/Klangfeld-${VERSION}-macos-${ARCH}.tar.gz"
