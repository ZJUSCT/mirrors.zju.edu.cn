#!/bin/sh
# 1. Use only the test mirror for CentOS Stream 9 BaseOS and AppStream.
# 2. Refresh repository metadata.
# 3. Install the test package and verify its RPM signature.
# 4. Check the installation and smoke-test the executable.
set -eu
export LC_ALL=C

MIRROR_HOST="${MIRROR_HOST:-mirrors.zju.edu.cn}"
STREAM=9-stream
step() { echo; echo "==== [${1}] ${2} ===="; }

step 1 "Configure DNF for $MIRROR_HOST"
rm -f /etc/yum.repos.d/*.repo
cat > /etc/yum.repos.d/mirror.repo <<EOF
[baseos]
name=CentOS Stream $STREAM - BaseOS
baseurl=http://$MIRROR_HOST/centos-stream/$STREAM/BaseOS/\$basearch/os/
skip_if_unavailable=0
gpgcheck=1
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-centosofficial

[appstream]
name=CentOS Stream $STREAM - AppStream
baseurl=http://$MIRROR_HOST/centos-stream/$STREAM/AppStream/\$basearch/os/
skip_if_unavailable=0
gpgcheck=1
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-centosofficial
EOF
cat /etc/yum.repos.d/mirror.repo

step 2 "Refresh DNF metadata"
dnf makecache --refresh

step 3 "Install the test package"
if [ -z "${PKG:-}" ]; then
    PKG=$(shuf -e tree jq bc -n1)
fi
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
echo "==== E2E PASS (centos-stream, $PKG, $MIRROR_HOST) ===="
