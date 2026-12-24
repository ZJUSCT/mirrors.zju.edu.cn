#!/bin/sh
# 1. Use the Arch Linux mirror as pacman's only server.
# 2. Refresh the repository databases.
# 3. Install a signed package with the image's keyring.
# 4. Check the installed version and run the executable.
set -eu
export LC_ALL=C
MIRROR_HOST="${MIRROR_HOST:-mirrors.zju.edu.cn}"
PKG="${PKG:-tree}"

echo "[1] Configure Arch Linux on $MIRROR_HOST"
echo "Server = http://$MIRROR_HOST/archlinux/\$repo/os/\$arch" > /etc/pacman.d/mirrorlist

echo "[2] Refresh pacman databases"
pacman -Syy --noconfirm

echo "[3] Install $PKG"
pacman -S --noconfirm "$PKG"

echo "[4] Verify $PKG"
pacman -Q "$PKG"
"$PKG" --version
echo "==== E2E PASS (archlinux, $PKG, $MIRROR_HOST) ===="
