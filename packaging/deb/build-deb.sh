#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:-1.0.0}"
ARCH="all"
PKG_NAME="voxa-linux_${VERSION}_${ARCH}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
STAGE="${ROOT}/dist/${PKG_NAME}"

rm -rf "${STAGE}"
mkdir -p "${STAGE}/DEBIAN" \
         "${STAGE}/usr/lib/voxa-linux" \
         "${STAGE}/usr/bin" \
         "${STAGE}/usr/lib/systemd/user" \
         "${STAGE}/usr/share/doc/voxa-linux"

cp -r "${ROOT}/voxalinux" "${STAGE}/usr/lib/voxa-linux/"
cp "${ROOT}/packaging/systemd/voxad.service" "${STAGE}/usr/lib/systemd/user/voxad.service"
sed -i 's|%h/.local/bin/voxad|/usr/bin/voxad|g' "${STAGE}/usr/lib/systemd/user/voxad.service"
cp "${ROOT}/packaging/config/config.example.json" "${STAGE}/usr/share/doc/voxa-linux/"

cat > "${STAGE}/usr/bin/voxad" <<'EOF'
#!/usr/bin/env python3
import sys
sys.path.insert(0, "/usr/lib/voxa-linux")
from voxalinux.daemon import main
main()
EOF
chmod +x "${STAGE}/usr/bin/voxad"

cat > "${STAGE}/usr/bin/voxa-ctl" <<'EOF'
#!/usr/bin/env python3
import sys
sys.path.insert(0, "/usr/lib/voxa-linux")
from voxalinux.cli import main
raise SystemExit(main())
EOF
chmod +x "${STAGE}/usr/bin/voxa-ctl"

cat > "${STAGE}/DEBIAN/control" <<EOF
Package: voxa-linux
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${ARCH}
Depends: python3 (>= 3.10)
Recommends: pipewire-bin | pulseaudio-utils, wl-clipboard, xclip, xdotool, ydotool
Maintainer: Voxa Linux Contributors
Description: Voice dictation daemon and desktop utility for Ubuntu 22.04+ (Wayland & X11)
 Hold a key, speak, release. Clean text lands at your cursor across Wayland and X11.
EOF

dpkg-deb --build "${STAGE}"
echo "Built ${STAGE}.deb"
