#!/bin/sh
# 1. Select the Fedora release and signing key shipped with the image.
# 2. Refresh only the mirrored Everything repository.
# 3. Install a signed RPM from that repository.
# 4. Check the installed version and run the executable.
set -eu
export LC_ALL=C
MIRROR_HOST="${MIRROR_HOST:-mirrors.zju.edu.cn}"
PKG="${PKG:-tree}"

release=$(rpm -E '%{fedora}')
echo "[1] Configure Fedora $release on $MIRROR_HOST"
key=RPM-GPG-KEY-fedora-$release-primary
keyfile=/usr/share/pki/rpm-gpg/$key
if [ ! -f "$keyfile" ]; then keyfile=/etc/pki/rpm-gpg/$key; fi
test -s "$keyfile"
cat > /etc/yum.repos.d/mirror.repo <<EOF
[mirror-test]
name=Fedora $release Everything
baseurl=http://$MIRROR_HOST/fedora/releases/$release/Everything/\$basearch/os/
skip_if_unavailable=0
gpgcheck=1
gpgkey=file://$keyfile
EOF

echo "[2] Refresh DNF metadata"
dnf -y --repo=mirror-test makecache --refresh

echo "[3] Install $PKG"
action=install
if rpm -q "$PKG" >/dev/null; then action=reinstall; fi
dnf -y --repo=mirror-test --setopt=install_weak_deps=False "$action" "$PKG"

echo "[4] Verify $PKG"
rpm -q "$PKG"
"$PKG" --version
echo "==== E2E PASS (fedora, $PKG, $MIRROR_HOST) ===="
