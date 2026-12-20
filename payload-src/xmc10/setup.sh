#!/bin/bash
# XMC10Linux first-setup: runs in-target from preseed late_command.
# Reproduces the current PortaBook default state. Idempotent-ish.
exec >>/var/log/xmc10-setup.log 2>&1
set -x
export DEBIAN_FRONTEND=noninteractive
SRC="$(cd "$(dirname "$0")" && pwd)"
TARGET_USER="$(awk -F: '$3>=1000 && $3<60000 {print $1; exit}' /etc/passwd)"
TARGET_USER="${TARGET_USER:-user}"
USER_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
USER_HOME="${USER_HOME:-/home/$TARGET_USER}"
echo "== XMC10Linux setup user=$TARGET_USER home=$USER_HOME src=$SRC"

# --- offline package install from on-ISO local pool ---------------------
# No network during install: desktop packages + backports kernel 7.3.4
# (matches real machine; pin 990 so apt upgrade keeps updating the
# kernel once online) + 6.12 headers for DKMS all come from
# /opt/xmc10-pool, copied from the ISO by late_command. Pool is
# deleted after install to save eMMC space.
PKGS="xfce4 xfce4-goodies lightdm xserver-xorg dbus-x11 network-manager network-manager-gnome wpasupplicant pipewire pipewire-pulse wireplumber alsa-utils pulseaudio-utils alsa-ucm-conf firmware-intel-sound firmware-sof-signed firmware-realtek fcitx5 fcitx5-mozc fcitx5-frontend-gtk3 firefox-esr fonts-noto-cjk bluez blueman python3-tk python3-gi gir1.2-gtk-3.0 dkms build-essential i2c-tools zram-tools sudo openssh-server pavucontrol gnome-calculator xfce4-pulseaudio-plugin pkexec"
mkdir -p /etc/apt/preferences.d /etc/apt/sources.list.d
cat > /etc/apt/preferences.d/backports-kernel.pref <<'EOF'
Package: /^linux-(image|headers|kbuild|compiler)-.*/
Pin: release n=trixie-backports
Pin-Priority: 990
EOF
if [ -d /opt/xmc10-pool ]; then
  mv /etc/apt/sources.list /etc/apt/sources.list.d-i 2>/dev/null || true
  rm -f /etc/apt/sources.list.d/*.list
  echo 'deb [trusted=yes] file:/opt/xmc10-pool ./' \
    > /etc/apt/sources.list.d/xmc10-local.list
  apt-get update -o Acquire::AllowInsecureRepositories=true || true
  apt-get install -y -o Dpkg::Options::=--force-confold $PKGS linux-image-amd64 linux-headers-amd64 \
    linux-headers-6.12.117+deb13-amd64 || \
    echo "WARNING offline pool install failed"
  rm -f /etc/apt/sources.list.d/xmc10-local.list
  rm -rf /opt/xmc10-pool
else
  echo "WARNING /opt/xmc10-pool missing, skipping package install"
fi
# Sources for later online use (Wi-Fi via NetworkManager after boot).
cat > /etc/apt/sources.list <<'EOF'
deb http://deb.debian.org/debian trixie main contrib non-free-firmware
deb http://deb.debian.org/debian trixie-updates main contrib non-free-firmware
deb http://deb.debian.org/debian-security trixie-security main contrib non-free-firmware
EOF
echo 'deb http://deb.debian.org/debian trixie-backports main contrib non-free-firmware' \
  > /etc/apt/sources.list.d/backports.list

# --- PortaBook-specific fixes -------------------------------------------
install -m 755 "$SRC"/fixes/usr/local/bin/portabook-panel-fix \
               "$SRC"/fixes/usr/local/bin/portabook-panel-watch \
               "$SRC"/fixes/usr/local/bin/portabook-backlight /usr/local/bin/
install -m 644 "$SRC"/fixes/etc/systemd/system/portabook-panel-fix.service \
               "$SRC"/fixes/etc/systemd/system/portabook-panel-watch.service \
               "$SRC"/fixes/etc/systemd/system/kingjim-delayed.service \
               /etc/systemd/system/
mkdir -p /usr/lib/systemd/system-sleep
install -m 755 "$SRC"/fixes/usr/lib/systemd/system-sleep/portabook-panel-fix \
               /usr/lib/systemd/system-sleep/
install -m 644 "$SRC"/fixes/etc/modprobe.d/*.conf /etc/modprobe.d/
mkdir -p /etc/modules-load.d
echo i2c-dev > /etc/modules-load.d/portabook-i2c-dev.conf
mkdir -p /lib/firmware/rtw88
install -m 644 "$SRC"/fixes/lib/firmware/rtw88/rtw8723b_fw.bin /lib/firmware/rtw88/
rm -rf /usr/src/kingjim-xmc10-1.0 /usr/src/rtw88-0.6
cp -a "$SRC"/fixes/usr/src/kingjim-xmc10-1.0 "$SRC"/fixes/usr/src/rtw88-0.6 /usr/src/
dkms add -m kingjim-xmc10 -v 1.0 2>/dev/null || true
dkms add -m rtw88 -v 0.6 2>/dev/null || true
for k in /lib/modules/*/; do
  kv="$(basename "$k")"
  [ -d "/lib/modules/$kv/build" ] || continue
  dkms install -m kingjim-xmc10 -v 1.0 -k "$kv" --force || \
    echo "WARNING kingjim DKMS failed for $kv"
  dkms install -m rtw88 -v 0.6 -k "$kv" --force || \
    echo "WARNING rtw88 DKMS failed for $kv"
done

# --- GRUB: C-state freeze fix + i915, no nomodeset, boot log visible ----
sed -i 's|^GRUB_CMDLINE_LINUX_DEFAULT=.*|GRUB_CMDLINE_LINUX_DEFAULT="intel_idle.max_cstate=1 i915.enable_psr=0 i915.enable_fbc=0 acpi_backlight=native"|' /etc/default/grub
grep -q '^GRUB_CMDLINE_LINUX_DEFAULT=' /etc/default/grub || \
  echo 'GRUB_CMDLINE_LINUX_DEFAULT="intel_idle.max_cstate=1 i915.enable_psr=0 i915.enable_fbc=0 acpi_backlight=native"' >> /etc/default/grub
# --- rebrand: derivative must not call itself Debian (trademark audit
# 2026-12-19). GRUB distributor, os-release and dpkg vendor become
# XMC10Linux; Parent/ID_LIKE keep the factual Debian relationship.
grep -q '^GRUB_DISTRIBUTOR=' /etc/default/grub && \
  sed -i 's|^GRUB_DISTRIBUTOR=.*|GRUB_DISTRIBUTOR="XMC10Linux"|' /etc/default/grub || \
  echo 'GRUB_DISTRIBUTOR="XMC10Linux"' >> /etc/default/grub
# grub-mkconfig also sources /etc/default/grub.d/*.cfg after
# /etc/default/grub, so pin the distributor there too (a later
# package cfg must not turn the boot menu back into "Debian ...").
mkdir -p /etc/default/grub.d
echo 'GRUB_DISTRIBUTOR="XMC10Linux"' > /etc/default/grub.d/xmc10.cfg
# desktop-base's 05_debian_theme puts a Debian-logo background on
# the GRUB menu; disable it so the boot screen is plain XMC10Linux.
[ -f /etc/grub.d/05_debian_theme ] && chmod -x /etc/grub.d/05_debian_theme
# /etc/os-release is normally a symlink to base-files' file; writing
# through it would be undone by the next base-files upgrade. Replace
# the symlink with our own regular file (it takes precedence).
rm -f /etc/os-release
cat > /etc/os-release <<'EOF2'
PRETTY_NAME="XMC10Linux (based on Debian 13)"
NAME="XMC10Linux"
VERSION_ID="13"
VERSION="13 (based on Debian trixie)"
ID=xmc10linux
ID_LIKE=debian
HOME_URL="https://www.debian.org/"
SUPPORT_URL="https://www.debian.org/support"
BUG_REPORT_URL="https://bugs.debian.org/"
EOF2
mkdir -p /etc/dpkg/origins
cat > /etc/dpkg/origins/xmc10linux <<'EOF2'
Vendor: XMC10Linux
Vendor-URL: https://www.debian.org/
Parent: Debian
Bugs: debbugs://bugs.debian.org
EOF2
ln -sf xmc10linux /etc/dpkg/origins/default
update-grub || true
# EFI boot entry: d-i registers the firmware entry as "debian" with
# the bootloader in EFI/debian/. Add an "XMC10Linux" entry pointing
# at a copy under EFI/XMC10Linux/ (shim included, so Secure Boot
# still works) and put it first in BootOrder. The debian folder and
# entry are deliberately KEPT as a fallback: renaming/removing them
# risks an unbootable machine for a purely cosmetic gain, and a
# later grub-efi/shim package upgrade will refresh EFI/debian only,
# so the copy is re-synced on every setup run. All steps are
# best-effort (|| true): if efivars are unavailable in the installer
# chroot, boot still works via the debian entry, just labelled so.
if [ -d /boot/efi/EFI/debian ]; then
  mkdir -p /boot/efi/EFI/XMC10Linux
  cp -a /boot/efi/EFI/debian/. /boot/efi/EFI/XMC10Linux/ || true
  if command -v efibootmgr >/dev/null 2>&1 && \
     [ -d /sys/firmware/efi/efivars ]; then
    esp_src="$(findmnt -no SOURCE /boot/efi 2>/dev/null || true)"
    esp_disk="$(lsblk -no PKNAME "$esp_src" 2>/dev/null | head -1)"
    esp_part="$(lsblk -no PARTN "$esp_src" 2>/dev/null | head -1)"
    loader='\EFI\XMC10Linux\shimx64.efi'
    [ -f /boot/efi/EFI/XMC10Linux/shimx64.efi ] || \
      loader='\EFI\XMC10Linux\grubx64.efi'
    if [ -n "$esp_disk" ] && [ -n "$esp_part" ] && \
       ! efibootmgr 2>/dev/null | grep -q 'XMC10Linux'; then
      efibootmgr --create --disk "/dev/$esp_disk" --part "$esp_part" \
        --label XMC10Linux --loader "$loader" || true
    fi
    # Move the XMC10Linux entry to the front of BootOrder, keeping
    # every existing entry (incl. debian) after it as fallback.
    xmc_entry="$(efibootmgr 2>/dev/null | \
      sed -n 's/^Boot\([0-9A-Fa-f]\{4\}\)\*\{0,1\} XMC10Linux.*/\1/p' | head -1)"
    old_order="$(efibootmgr 2>/dev/null | \
      sed -n 's/^BootOrder: //p' | head -1)"
    if [ -n "$xmc_entry" ] && [ -n "$old_order" ]; then
      rest="$(echo "$old_order" | tr ',' '\n' | \
        grep -v -i "^$xmc_entry\$" | paste -sd, -)"
      efibootmgr --bootorder "$xmc_entry${rest:+,$rest}" || true
    fi
  fi
fi

# --- no swap partition/file, zram only -----------------------------------
sed -i '/[[:space:]]swap[[:space:]]/d' /etc/fstab || true
systemctl enable zramswap.service 2>/dev/null || true

# --- lightdm autologin ----------------------------------------------------
mkdir -p /etc/lightdm/lightdm.conf.d
cat > /etc/lightdm/lightdm.conf.d/50-autologin.conf <<EOF
[Seat:*]
autologin-user=$TARGET_USER
autologin-user-timeout=0
user-session=xfce
EOF

# --- login greeter wallpaper ---------------------------------------------
# lightdm-gtk-greeter otherwise falls back to desktop-base's active
# theme wallpaper, which shows a big "debian 13" logo on the login
# screen (spotted on real hardware 2026-12-20; the GRUB theme was
# already disabled above, the greeter was missed). Install our own
# wallpaper and pin the greeter to it: conf.d drop-in plus rewriting
# any background= line in the main greeter conf (older greeter
# versions only read the main file). user-background=false stops the
# greeter from swapping in the user's desktop wallpaper.
install -D -m 644 "$SRC/wallpaper/xmc10linux.png" \
  /usr/share/backgrounds/xmc10linux.png
mkdir -p /etc/lightdm/lightdm-gtk-greeter.conf.d
cat > /etc/lightdm/lightdm-gtk-greeter.conf.d/50-xmc10.conf <<'EOF'
[greeter]
background=/usr/share/backgrounds/xmc10linux.png
user-background=false
EOF
if [ -f /etc/lightdm/lightdm-gtk-greeter.conf ]; then
  if grep -q '^background=' /etc/lightdm/lightdm-gtk-greeter.conf; then
    sed -i 's|^background=.*|background=/usr/share/backgrounds/xmc10linux.png|' \
      /etc/lightdm/lightdm-gtk-greeter.conf
  else
    sed -i 's|^\[greeter\]|[greeter]\nbackground=/usr/share/backgrounds/xmc10linux.png\nuser-background=false|' \
      /etc/lightdm/lightdm-gtk-greeter.conf
  fi
  grep -q '^user-background=' /etc/lightdm/lightdm-gtk-greeter.conf || \
    sed -i 's|^background=.*|&\nuser-background=false|' \
      /etc/lightdm/lightdm-gtk-greeter.conf
else
  cp /etc/lightdm/lightdm-gtk-greeter.conf.d/50-xmc10.conf \
     /etc/lightdm/lightdm-gtk-greeter.conf
fi

# --- polkit: netdev may operate NetworkManager from GUI ------------------
mkdir -p /etc/polkit-1/rules.d
cat > /etc/polkit-1/rules.d/49-xmc10-network.rules <<'EOF'
polkit.addRule(function(action, subject) {
    if (action.id.indexOf("org.freedesktop.NetworkManager.") == 0 &&
        subject.isInGroup("netdev")) {
        return polkit.Result.YES;
    }
});
EOF
usermod -aG netdev,bluetooth,audio,video,plugdev,dip "$TARGET_USER" || true

# --- backlight / brightness adjustment -----------------------------------
# Monitor brightness adjustment did not work on real hardware
# (2026-12-20). Root cause found on the real machine: pkexec was
# not installed (Debian trixie splits it out of policykit-1;
# nothing in PKGS depended on it), so xfce4-power-manager could
# not run xfpm-power-backlight-helper at all. pkexec is now in
# PKGS. intel_backlight itself works (max 100, logind
# SetBrightness verified 99->50->99 on the real machine).
# Belt and braces for the rest of the chain:
# (a) acpi_backlight=native in the GRUB cmdline above, so no
#     acpi_video0 device shadows intel_backlight and the xfpm
#     helper cannot pick the wrong (dead) device;
# (b) udev rule giving the video group write access to the
#     brightness attribute (sysfs attrs are root:root 0644 and
#     udev GROUP=/MODE= do not apply, hence RUN chgrp/chmod);
# (c) polkit rule allowing the xfpm backlight helper for the
#     video group even if logind does not mark the session active
#     (the shipped policy is allow_active=yes, allow_inactive=no,
#     so an inactive-seeming autologin session would silently
#     fail with no auth dialog). The user is in video (above).
# portabook-backlight (Crystal Cove PMIC direct) stays as a spare;
# it bypasses intel_backlight and is not used by xfpm.
mkdir -p /etc/udev/rules.d
cat > /etc/udev/rules.d/90-xmc10-backlight.rules <<'EOF'
SUBSYSTEM=="backlight", ACTION=="add", KERNEL=="intel_backlight", RUN+="/usr/bin/chgrp video /sys/class/backlight/intel_backlight/brightness", RUN+="/usr/bin/chmod g+w /sys/class/backlight/intel_backlight/brightness"
EOF
cat > /etc/polkit-1/rules.d/49-xmc10-backlight.rules <<'EOF'
polkit.addRule(function(action, subject) {
    if (action.id == "org.xfce.power.backlight-helper" &&
        subject.isInGroup("video")) {
        return polkit.Result.YES;
    }
});
EOF

# --- theme / launcher / memo editor --------------------------------------
mkdir -p /usr/share/themes "$USER_HOME/.themes"
rm -rf /usr/share/themes/XMC98 "$USER_HOME/.themes/XMC98"
cp -a "$SRC/theme/XMC98" /usr/share/themes/
cp -a "$SRC/theme/XMC98" "$USER_HOME/.themes/"
rm -rf "$USER_HOME/xmc-launcher" "$USER_HOME/memo-editor"
cp -a "$SRC/launcher" "$USER_HOME/xmc-launcher"
cp -a "$SRC/memo-editor" "$USER_HOME/memo-editor"
chmod +x "$USER_HOME/memo-editor/run.sh" "$USER_HOME/memo-editor/memo.py" 2>/dev/null || true
sed -i "s|/home/user/|$USER_HOME/|g" "$USER_HOME/xmc-launcher/config.json" 2>/dev/null || true
# MENU panel plugin: prebuilt .so (built against Debian trixie
# libxfce4panel 4.20) + plugin desktop file, so the panel default
# (xfce4-panel.xml, xmcmenu first) works from first login. Clicking
# MENU toggles the launcher via SIGUSR1; the launcher itself no
# longer appears in the window list (SKIP_TASKBAR/SKIP_PAGER).
PLUGIN_LIBDIR="$(dirname "$(ls /usr/lib/*/xfce4/panel/plugins/libtasklist.so 2>/dev/null | head -1)")"
[ -n "$PLUGIN_LIBDIR" ] && [ "$PLUGIN_LIBDIR" != "." ] || \
  PLUGIN_LIBDIR=/usr/lib/x86_64-linux-gnu/xfce4/panel/plugins
install -D -m 755 "$SRC/launcher/panel-plugin/libxmcmenu.so" \
  "$PLUGIN_LIBDIR/libxmcmenu.so"
install -D -m 644 "$SRC/launcher/panel-plugin/xmcmenu.desktop" \
  /usr/share/xfce4/panel/plugins/xmcmenu.desktop
mkdir -p "$USER_HOME/memo" "$USER_HOME/.local/share/applications"
cp -a "$USER_HOME/memo-editor/memo.desktop" \
      "$USER_HOME/.local/share/applications/" 2>/dev/null || true

# --- user defaults: xfconf (panel top 24px, theme, compositing off,
#     power, pointer acceleration 1.5 via pointers.xml), fcitx5 profile pre-seeded BEFORE first start, autostart,
#     wireplumber UCM HiFi default profile --------------------------------
mkdir -p "$USER_HOME/.config/xfce4/xfconf/xfce-perchannel-xml" \
         "$USER_HOME/.config/fcitx5" \
         "$USER_HOME/.config/autostart" \
         "$USER_HOME/.local/state/wireplumber"
cp -a "$SRC"/defaults/xfconf/*.xml \
      "$USER_HOME/.config/xfce4/xfconf/xfce-perchannel-xml/"
cat > "$USER_HOME/.config/fcitx5/profile" <<'EOF'
[Groups/0]
Name=Default
Default Layout=jp
DefaultIM=mozc

[Groups/0/Items/0]
Name=keyboard-jp
Layout=

[Groups/0/Items/1]
Name=mozc
Layout=

[GroupOrder]
0=Default
EOF
cat > "$USER_HOME/.xprofile" <<'EOF'
export GTK_IM_MODULE=fcitx
export QT_IM_MODULE=fcitx
export XMODIFIERS=@im=fcitx
export SDL_IM_MODULE=fcitx
EOF
cat > "$USER_HOME/.config/autostart/xmc-launcher.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=XMC Launcher
Exec=python3 $USER_HOME/xmc-launcher/launcher.py
X-GNOME-Autostart-enabled=true
EOF
cat > "$USER_HOME/.config/autostart/org.fcitx.Fcitx5.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Fcitx 5
Exec=fcitx5
X-GNOME-Autostart-enabled=true
EOF
cat > "$USER_HOME/.local/state/wireplumber/default-profile" <<'EOF'
[default-profile]
alsa_card.platform-cht-bsw-rt5672=HiFi (Mic2, Speaker1)
EOF
# --- English home folder names, always -----------------------------------
# The installer runs in ja_JP (language/country preseed, and the manual
# entry asks), so localechooser makes ja_JP the installed default locale
# despite the locales preseed, and xdg-user-dirs-update then creates
# Japanese-named home folders (Desktop=デスクトップ etc.) on first
# login. The user hates Japanese folder names and wants an English UI,
# so pin the system locale to en_US.UTF-8 (ja_JP.UTF-8 is still
# generated for input/apps) and pre-create the XDG user dirs with
# English names + user-dirs.dirs before first login. enabled=False in
# /etc/xdg/user-dirs.conf stops xdg-user-dirs-update from renaming
# them later if the session locale ever changes.
echo 'LANG=en_US.UTF-8' > /etc/default/locale
mkdir -p /etc/xdg
cat > /etc/xdg/user-dirs.conf <<'EOF'
enabled=False
EOF
mkdir -p "$USER_HOME/Desktop" "$USER_HOME/Downloads" \
         "$USER_HOME/Templates" "$USER_HOME/Public" \
         "$USER_HOME/Documents" "$USER_HOME/Music" \
         "$USER_HOME/Pictures" "$USER_HOME/Videos" \
         "$USER_HOME/.config"
cat > "$USER_HOME/.config/user-dirs.dirs" <<'EOF'
XDG_DESKTOP_DIR="$HOME/Desktop"
XDG_DOWNLOAD_DIR="$HOME/Downloads"
XDG_TEMPLATES_DIR="$HOME/Templates"
XDG_PUBLICSHARE_DIR="$HOME/Public"
XDG_DOCUMENTS_DIR="$HOME/Documents"
XDG_MUSIC_DIR="$HOME/Music"
XDG_PICTURES_DIR="$HOME/Pictures"
XDG_VIDEOS_DIR="$HOME/Videos"
EOF
echo 'en_US' > "$USER_HOME/.config/user-dirs.locale"
chown -R "$TARGET_USER:" "$USER_HOME"

# --- services --------------------------------------------------------------
systemctl daemon-reload || true
systemctl enable lightdm NetworkManager bluetooth \
  portabook-panel-fix.service portabook-panel-watch.service \
  kingjim-delayed.service 2>/dev/null || true
systemctl set-default graphical.target || true
update-initramfs -u -k all || true
echo "== XMC10Linux setup done"
