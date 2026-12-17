#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
APPDIR="${ROOT}/dist/VoxaLinux.AppDir"

rm -rf "${APPDIR}"
mkdir -p "${APPDIR}/usr/bin" "${APPDIR}/usr/lib/voxa-linux" "${APPDIR}/usr/share/icons/hicolor/256x256/apps"

cp -r "${ROOT}/voxalinux" "${APPDIR}/usr/lib/voxa-linux/"
cp "${ROOT}/electron/tray.png" "${APPDIR}/voxa-linux.png"
cp "${ROOT}/electron/tray.png" "${APPDIR}/usr/share/icons/hicolor/256x256/apps/voxa-linux.png"

cat > "${APPDIR}/voxa-linux.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Voxa Linux
Exec=voxa-ctl
Icon=voxa-linux
Categories=Utility;Audio;
EOF

cat > "${APPDIR}/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "$0")")"
export PYTHONPATH="${HERE}/usr/lib/voxa-linux:${PYTHONPATH:-}"
if [ "${1:-}" = "daemon" ]; then
  shift
  exec python3 -m voxalinux.daemon "$@"
fi
exec python3 -m voxalinux.cli "$@"
EOF
chmod +x "${APPDIR}/AppRun"

if command -v appimagetool >/dev/null 2>&1; then
  appimagetool "${APPDIR}" "${ROOT}/dist/VoxaLinux-x86_64.AppImage"
  echo "Built ${ROOT}/dist/VoxaLinux-x86_64.AppImage"
else
  echo "AppDir staged at ${APPDIR}. Install appimagetool to produce .AppImage."
fi
