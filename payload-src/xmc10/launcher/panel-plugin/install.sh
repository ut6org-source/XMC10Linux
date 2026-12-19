#!/bin/sh
# Build and install the MENU panel plugin (system-wide, needs sudo).
# After this, add "MENU" from Panel Preferences > Items > Add.
set -eu
cd "$(dirname "$0")"

if ! pkg-config --exists libxfce4panel-2.0; then
    echo "libxfce4panel-2.0-dev が必要です: sudo apt install libxfce4panel-2.0-dev" >&2
    exit 1
fi

gcc -shared -fPIC -O2 -Wall -o libxmcmenu.so xmcmenu.c \
    $(pkg-config --cflags --libs libxfce4panel-2.0)

LIBDIR=$(pkg-config --variable=libdir libxfce4panel-2.0)
# Debian/Ubuntu: /usr/lib/x86_64-linux-gnu
sudo install -D -m 755 libxmcmenu.so "$LIBDIR/xfce4/panel/plugins/libxmcmenu.so"
sudo install -D -m 644 xmcmenu.desktop /usr/share/xfce4/panel/plugins/xmcmenu.desktop
echo "installed. パネル設定 > アイテム > 追加 から MENU を追加してください。"
