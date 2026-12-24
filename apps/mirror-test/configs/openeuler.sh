#!/bin/sh
# 1. Use the mirrored openEuler OS repository and the image's signing key.
# 2. Refresh the repository metadata.
# 3. Install a signed RPM from the mirror.
# 4. Check the installed version and run the executable.
set -eu
export LC_ALL=C
MIRROR_HOST="${MIRROR_HOST:-mirrors.zju.edu.cn}"
PKG="${PKG:-tree}"
VER="${VER:-24.03-LTS-SP4}"

echo "[1] Configure openEuler $VER on $MIRROR_HOST"
rm -f /etc/yum.repos.d/*.repo
cat > /etc/yum.repos.d/mirror.repo <<EOF
[mirror-test]
name=openEuler $VER
baseurl=http://$MIRROR_HOST/openeuler/openEuler-$VER/OS/\$basearch/
skip_if_unavailable=0
gpgcheck=1
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-openEuler
EOF

echo "[2] Refresh DNF metadata"
dnf -y makecache --refresh

echo "[3] Install $PKG"
action=install
if rpm -q "$PKG" >/dev/null; then action=reinstall; fi
dnf -y "$action" "$PKG"

echo "[4] Verify $PKG"
rpm -q "$PKG"
"$PKG" --version
echo "==== E2E PASS (openeuler, $PKG, $MIRROR_HOST) ===="
