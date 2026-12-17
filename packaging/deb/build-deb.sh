#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:-3.0.0}"
VERSION="${VERSION#v}"
ARCH="all"
PKG_NAME="klangfeld_${VERSION}_${ARCH}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
STAGE="${ROOT}/dist/${PKG_NAME}"

rm -rf "${STAGE}"
mkdir -p "${STAGE}/DEBIAN" \
         "${STAGE}/usr/lib/klangfeld" \
         "${STAGE}/usr/bin" \
         "${STAGE}/usr/lib/systemd/user" \
         "${STAGE}/usr/share/applications" \
         "${STAGE}/usr/share/icons/hicolor/256x256/apps" \
         "${STAGE}/usr/share/doc/klangfeld"

cp -r "${ROOT}/klangfeld" "${STAGE}/usr/lib/klangfeld/"
cp -r "${ROOT}/electron" "${STAGE}/usr/lib/klangfeld/ui"
cp "${ROOT}/packaging/systemd/klangfeld-d.service" "${STAGE}/usr/lib/systemd/user/klangfeld-d.service"
sed -i 's|%h/.local/bin/klangfeld-d|/usr/bin/klangfeld-d|g' "${STAGE}/usr/lib/systemd/user/klangfeld-d.service"
cp "${ROOT}/packaging/config/config.example.json" "${STAGE}/usr/share/doc/klangfeld/"
cp "${ROOT}/packaging/udev/99-voxa-uinput.rules" "${STAGE}/usr/share/doc/klangfeld/"
cp "${ROOT}/electron/tray.png" "${STAGE}/usr/share/icons/hicolor/256x256/apps/klangfeld.png"

cat > "${STAGE}/usr/share/applications/klangfeld.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Klangfeld
Comment=Voice dictation and permission-gated voice actions
Exec=klangfeld-ctl toggle
Icon=klangfeld
Categories=Utility;Audio;
EOF

cat > "${STAGE}/usr/bin/klangfeld-d" <<'EOF'
#!/usr/bin/env python3
import sys
sys.path.insert(0, "/usr/lib/klangfeld")
from klangfeld.daemon import main
main()
EOF
chmod +x "${STAGE}/usr/bin/klangfeld-d"

cat > "${STAGE}/usr/bin/klangfeld-ctl" <<'EOF'
#!/usr/bin/env python3
import sys
sys.path.insert(0, "/usr/lib/klangfeld")
from klangfeld.cli import main
raise SystemExit(main())
EOF
chmod +x "${STAGE}/usr/bin/klangfeld-ctl"

cat > "${STAGE}/DEBIAN/control" <<EOF
Package: klangfeld
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${ARCH}
Depends: python3 (>= 3.10)
Recommends: pipewire-bin | pulseaudio-utils, wl-clipboard, xclip, xdotool, ydotool
Maintainer: Klangfeld Contributors
Description: User-first voice dictation & voice-action daemon (Wayland & X11)
 Hold a key, speak, release. Clean text lands at your cursor across Wayland and X11.
EOF

dpkg-deb --build "${STAGE}" "${ROOT}/dist/${PKG_NAME}.deb"
cp "${ROOT}/dist/${PKG_NAME}.deb" "${ROOT}/dist/klangfeld-linux-all.deb"
echo "Built ${ROOT}/dist/${PKG_NAME}.deb"
