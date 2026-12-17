#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:-3.0.0}"
VERSION="${VERSION#v}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
APPDIR="${ROOT}/dist/Klangfeld.AppDir"

rm -rf "${APPDIR}"
mkdir -p "${APPDIR}/usr/bin" \
         "${APPDIR}/usr/lib/klangfeld" \
         "${APPDIR}/usr/share/icons/hicolor/256x256/apps"

cp -r "${ROOT}/klangfeld" "${APPDIR}/usr/lib/klangfeld/"
cp -r "${ROOT}/electron" "${APPDIR}/usr/lib/klangfeld/ui"
cp "${ROOT}/electron/tray.png" "${APPDIR}/klangfeld.png"
cp "${ROOT}/electron/tray.png" "${APPDIR}/usr/share/icons/hicolor/256x256/apps/klangfeld.png"

cat > "${APPDIR}/klangfeld.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Klangfeld
Exec=klangfeld-ctl
Icon=klangfeld
Categories=Utility;Audio;
EOF

cat > "${APPDIR}/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "$0")")"
export PYTHONPATH="${HERE}/usr/lib/klangfeld:${PYTHONPATH:-}"
if [ "${1:-}" = "daemon" ]; then
  shift
  exec python3 -m klangfeld.daemon "$@"
fi
exec python3 -m klangfeld.cli "$@"
EOF
chmod +x "${APPDIR}/AppRun"

if command -v appimagetool >/dev/null 2>&1; then
  export ARCH="${ARCH:-x86_64}"
  APPIMAGE_EXTRACT_AND_RUN=1 appimagetool "${APPDIR}" "${ROOT}/dist/Klangfeld-${VERSION}-x86_64.AppImage"
  cp "${ROOT}/dist/Klangfeld-${VERSION}-x86_64.AppImage" "${ROOT}/dist/klangfeld-linux-x86_64.AppImage"
  echo "Built ${ROOT}/dist/Klangfeld-${VERSION}-x86_64.AppImage"
else
  tar -czf "${ROOT}/dist/Klangfeld-${VERSION}-linux-portable.tar.gz" -C "${ROOT}/dist" "Klangfeld.AppDir"
  echo "AppDir staged at ${APPDIR}. Install appimagetool to produce .AppImage."
fi
