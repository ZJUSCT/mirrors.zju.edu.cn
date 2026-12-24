#!/bin/sh
# 1. Point APT at the mirrored Kali rolling repository.
# 2. Refresh and authenticate the index.
# 3. Download and install the test package.
# 4. Verify its installation and run it.
set -eu
export LC_ALL=C
MIRROR_HOST="${MIRROR_HOST:-mirrors.zju.edu.cn}"
PKG="${PKG:-tree}"

echo "[1] Configure Kali on $MIRROR_HOST"
rm -f /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources
cat > /etc/apt/sources.list <<EOF
deb http://$MIRROR_HOST/kali kali-rolling main contrib non-free non-free-firmware
EOF

echo "[2] Refresh APT metadata"
apt-get update --error-on=any -o Acquire::http::AllowRedirect=false -o Acquire::Retries=2

echo "[3] Install $PKG"
DEBIAN_FRONTEND=noninteractive apt-get install -o Acquire::http::AllowRedirect=false -y --reinstall --no-install-recommends "$PKG"

echo "[4] Verify $PKG"
dpkg-query -W -f='${Status}\n' "$PKG" | grep -qx 'install ok installed'
"$PKG" --version
echo "==== E2E PASS (kali, $PKG, $MIRROR_HOST) ===="
