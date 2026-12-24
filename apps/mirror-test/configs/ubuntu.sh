#!/bin/sh
# 1. Use only the test mirror for Ubuntu main and universe, including updates and security.
# 2. Refresh package indexes and verify release signatures.
# 3. Download and install the test package.
# 4. Check the installation and smoke-test the executable.
set -eu
export LC_ALL=C

MIRROR_HOST="${MIRROR_HOST:-mirrors.zju.edu.cn}"
step() { echo; echo "==== [${1}] ${2} ===="; }

step 1 "Configure APT for $MIRROR_HOST"
. /etc/os-release
rm -f /etc/apt/sources.list /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources
cat > /etc/apt/sources.list.d/mirror.sources <<EOF
Types: deb
URIs: http://$MIRROR_HOST/ubuntu
Suites: $VERSION_CODENAME ${VERSION_CODENAME}-updates ${VERSION_CODENAME}-security
Components: main universe
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
EOF
echo "suite=$VERSION_CODENAME mirror=$MIRROR_HOST"

step 2 "Refresh APT metadata"
apt-get update --error-on=any -o Acquire::http::AllowRedirect=false -o Acquire::Retries=2

step 3 "Install the test package"
if [ -z "${PKG:-}" ]; then
    PKG=$(shuf -e tree jq hello -n1)
fi
echo "Package: $PKG"
DEBIAN_FRONTEND=noninteractive apt-get install -o Acquire::http::AllowRedirect=false -y --reinstall --no-install-recommends "$PKG"

step 4 "Verify $PKG"
dpkg-query -W -f='${Status}\n' "$PKG" | grep -qx 'install ok installed'
case "$PKG" in
    sl) test -x /usr/games/sl ;;
    bsdgames) /usr/games/fortune -s ;;
    *) "$PKG" --version ;;
esac

echo
echo "==== E2E PASS (ubuntu, $PKG, $MIRROR_HOST) ===="
