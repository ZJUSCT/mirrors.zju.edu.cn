#!/bin/sh
# 1. Use the archived CentOS 7 base, updates and extras repositories.
# 2. Refresh all three repositories with yum.
# 3. Install an RPM using the image's CentOS signing key.
# 4. Check the installed version and run the executable.
set -eu
export LC_ALL=C
MIRROR_HOST="${MIRROR_HOST:-mirrors.zju.edu.cn}"
PKG="${PKG:-tree}"

echo "[1] Configure CentOS Vault on $MIRROR_HOST"
rm -f /etc/yum.repos.d/*.repo
for repo in os updates extras; do
    cat >> /etc/yum.repos.d/mirror.repo <<EOF
[$repo]
name=CentOS 7.9.2009 $repo
baseurl=http://$MIRROR_HOST/centos-vault/7.9.2009/$repo/\$basearch/
skip_if_unavailable=0
gpgcheck=1
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-CentOS-7
EOF
done

echo "[2] Refresh yum metadata"
yum makecache fast

echo "[3] Install $PKG"
action=install
if rpm -q "$PKG" >/dev/null; then action=reinstall; fi
yum -y "$action" "$PKG"

echo "[4] Verify $PKG"
rpm -q "$PKG"
"$PKG" --version
echo "==== E2E PASS (centos-vault, $PKG, $MIRROR_HOST) ===="
