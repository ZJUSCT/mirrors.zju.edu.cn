#!/bin/sh
# 1. Use only the mirrored AOSC OS stable repository.
# 2. Refresh the signed repository metadata with oma.
# 3. Download the test package even if it is already installed.
# 4. Verify its installation and run the executable.
set -eu
export LC_ALL=C
MIRROR_HOST="${MIRROR_HOST:-mirrors.zju.edu.cn}"
PKG="${PKG:-tree}"

echo "[1] Configure AOSC OS on $MIRROR_HOST"
rm -f /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources
echo "deb http://$MIRROR_HOST/anthon/debs stable main" > /etc/apt/sources.list

echo "[2] Refresh oma metadata"
oma refresh --no-amo

echo "[3] Download and install $PKG"
cd "$(mktemp -d)"
oma download --no-amo "$PKG"
oma install --no-refresh -y --reinstall ./*.deb

echo "[4] Verify $PKG"
dpkg-query -W -f='${Status}\n' "$PKG" | grep -qx 'install ok installed'
"$PKG" --version
echo "==== E2E PASS (anthon, $PKG, $MIRROR_HOST) ===="
