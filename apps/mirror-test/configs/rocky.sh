#!/bin/sh
# 1. Use only the test mirror for Rocky Linux 9 BaseOS.
# 2. Refresh repository metadata.
# 3. Install the test package and verify its RPM signature.
# 4. Check the installation and smoke-test the executable.
set -eu
export LC_ALL=C

MIRROR_HOST="${MIRROR_HOST:-mirrors.zju.edu.cn}"
step() { echo; echo "==== [${1}] ${2} ===="; }

step 1 "Configure DNF for $MIRROR_HOST"
rm -f /etc/yum.repos.d/*.repo
cat > /etc/yum.repos.d/mirror.repo <<EOF
[baseos]
name=Rocky BaseOS
baseurl=http://$MIRROR_HOST/rocky/9/BaseOS/x86_64/os/
skip_if_unavailable=0
gpgcheck=1
enabled=1
countme=0
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-Rocky-9
EOF
cat /etc/yum.repos.d/mirror.repo

step 2 "Refresh DNF metadata"
dnf makecache --refresh

step 3 "Install the test package"
PKG="${PKG:-bc}"
echo "Package: $PKG"
action=install
if rpm -q "$PKG" >/dev/null; then
    action=reinstall
fi
dnf -y --setopt=install_weak_deps=False "$action" "$PKG"

step 4 "Verify $PKG"
rpm -q "$PKG"
case "$PKG" in
    bc) test "$(echo '2^10' | bc)" = 1024 ;;
    *) "$PKG" --version ;;
esac

echo
echo "==== E2E PASS (rocky, $PKG, $MIRROR_HOST) ===="
