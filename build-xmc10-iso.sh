#!/bin/bash
# XMC10Linux ISO builder: Debian 13 netinst + preseed + payload.
# Current PortaBook state as default. Manual install is the main entry;
# full-auto entry kept as non-default verification (erases eMMC).
# OFFLINE install: all packages (incl. backports kernel 7.3.4) are in
# an on-ISO local pool at /xmc10-pool; no wireless/USB-LAN is needed
# during install. Network steps are skipped entirely and hardware
# detection is minimised (2026-12-19 real-machine findings):
# - preseed is embedded in the initrd (/preseed.cfg, loaded by
#   S30initrd-preseed before the menu starts), not preseed/file on CD.
#   netcfg/enable=false alone does NOT skip ethdetect: ethdetect
#   (menu 1700) ignores it and, with r8723bs blacklisted and no
#   USB-LAN, prompts "no ethernet card / driver list" -- the screen
#   where the keyboard was dead. Preseed ethdetect/module_select=
#   "no ethernet card" so that prompt is never shown.
# - /usr/bin/hw-detect is replaced with a minimal version: explicit
#   modprobe of only the needed modules (I2C-HID keyboard, eMMC,
#   USB storage, filesystems) and udev trigger limited to
#   input/block/mmc/usb. The stock hw-detect runs update-dev (full
#   udev trigger, every modalias module) and the keyboard dies
#   during/after it (i2c_designware timeouts seen earlier).
# - start-udev likewise: no full trigger at boot, explicit loads
#   and limited triggers only, then the keyboard watchdog.
# - 2026-12-19 evening: install reached pkgsel, then the keyboard
#   was dead at the popularity-contest question (long no-typing
#   phase). Preseed now answers popcon and all other target-side
#   debconf questions, watchdog v3 turns runtime PM off for every
#   device and proactively re-binds I2C-HID after 120s without a
#   keyboard IRQ, cmdline adds consoleblank=0 / pcie_aspm=off /
#   processor.max_cstate=1.
# - 2026-12-19 evening 2: real-machine manual install SUCCEEDED
#   (launcher, kanji input, sound all confirmed by the user).
#   Remaining nits fixed: preseed locale was en_US.UTF-8, so after
#   choosing Japanese the location screen defaulted to North
#   America/US; preseed language=ja / country=JP /
#   locale=ja_JP.UTF-8 (manual entry still asks, Japanese is the
#   default; installed-system locale stays en_US via the locales
#   preseed below). Also answer partman-basicfilesystems/no_swap
#   so the "no swap partition, return to menu?" warning (swap is
#   intentionally absent, zram instead) is not shown.
# payload (fixes/theme/launcher/memo/defaults) is on the ISO at /xmc10.
# Run with payload-src/ next to this script (see README).
# Test (non-public) builds also need XMC10_TEST_PASSWORD set in the
# environment for the full-auto entry's test account; it is never
# stored in this repository. Public builds do not use it.
# Public build: XMC10_PUBLIC=1 ./build-xmc10-iso.sh
#   - manual install entry only (no full-auto GRUB/isolinux entry,
#     no preseed-auto.cfg, no initrd-xmc10-auto.gz, and therefore
#     no test account credentials anywhere in the ISO)
#   - volid XMC10LINUX and release wording in the disc docs
#     (no "test build")
#   - default output ~/shared/xmc10linux.iso (test ISO untouched)
# Default (XMC10_PUBLIC unset/0) is the test build, unchanged:
# manual + full-auto entries, volid XMC10LINUX_TEST,
# output ~/shared/xmc10linux-test.iso.
set -euo pipefail
PUBLIC="${XMC10_PUBLIC:-0}"
DEB_VER="${DEB_VER:-13.8.0}"
ISO_NAME="debian-${DEB_VER}-amd64-netinst.iso"
ISO_URL="https://cdimage.debian.org/debian-cd/current/amd64/iso-cd/${ISO_NAME}"
SUMS_URL="https://cdimage.debian.org/debian-cd/current/amd64/iso-cd/SHA256SUMS"
WORK="${WORK:-$HOME/xmc10-build}"
if [ "$PUBLIC" = 1 ]; then
  OUT="${OUT:-$HOME/shared/xmc10linux.iso}"
else
  OUT="${OUT:-$HOME/shared/xmc10linux-test.iso}"
fi
PAYLOAD="${PAYLOAD:-$(cd "$(dirname "$0")" && pwd)/payload-src}"
if [ "$PUBLIC" != 1 ] && [ -z "${XMC10_TEST_PASSWORD:-}" ]; then
  echo "test build needs XMC10_TEST_PASSWORD in the environment (or build with XMC10_PUBLIC=1)" >&2; exit 1
fi
POOL_DEBS="${POOL_DEBS:-$HOME/xmc10-pool-build/apt/cache/archives}"
# Never let a public build overwrite the test ISO (or vice versa
# is fine, but the test ISO may still be under real-machine test).
if [ "$PUBLIC" = 1 ] && [ "$(basename "$OUT")" = "xmc10linux-test.iso" ]; then
  echo "refusing: public build OUT must not be xmc10linux-test.iso" >&2; exit 1
fi
[ -d "$POOL_DEBS" ] || { echo "pool debs missing: $POOL_DEBS" >&2; exit 1; }
[ -d "$PAYLOAD/xmc10" ] || { echo "payload missing: $PAYLOAD/xmc10" >&2; exit 1; }
mkdir -p "$WORK" "$(dirname "$OUT")"
cd "$WORK"
if [ ! -f "$ISO_NAME" ]; then
  cp "$HOME/portabook-distro-build/$ISO_NAME" . 2>/dev/null || wget "$ISO_URL"
fi
wget -q -O SHA256SUMS "$SUMS_URL" || true
[ -s SHA256SUMS ] && sha256sum -c --ignore-missing SHA256SUMS || true
rm -rf extract overlay
mkdir -p extract overlay/usr/lib/debian-installer overlay/etc/modprobe.d overlay/usr/bin
# Belt and braces against soc_button_array (ACPI0011 gpio-keys with
# KEY_LEFTMETA stuck on, which kills the built-in keyboard in the
# installer after hw-detect): kernel-level module_blacklist on the
# cmdline, plus blacklist+install directives in the installer rootfs
# (blacklist alone only blocks alias loads, not explicit modprobe).
cat > overlay/etc/modprobe.d/xmc10-blacklist.conf <<'EOF2'
blacklist soc_button_array
install soc_button_array /bin/true
# Installer only: staging r8723bs loads at hw-detect and the keyboard
# dies by the wireless netcfg screen (SSID list shown, no response).
# Install over USB-LAN instead; rtw88 is set up in the installed system.
blacklist r8723bs
install r8723bs /bin/true
EOF2
# Watchdog v3 (2026-12-19 evening, keyboard now survives hw-detect
# and network skipping but dies by the popularity-contest question
# in pkgsel, i.e. after minutes of no typing during package setup):
# prime suspect is runtime PM / autosuspend somewhere in the
# I2C-HID chain (HID, I2C client, LPSS controller, GPIO/pinctrl,
# ACPI, PCI parent) failing to wake, a silent wedge with the input
# device still present and no i2c timeout in the log -- the old
# watchdog only reacted to timeouts / vanished input devices.
# v3: (a) runtime PM off for EVERY device under /sys/devices, not
# just HID/I2C/LPSS (parent PCI/GPIO/ACPI nodes were not covered),
# (b) track the keyboard IRQ count; if it has not moved for 120s
# (user not typing, e.g. long pkgsel/setup phase), proactively
# re-bind I2C-HID in the background so a silent wedge is cleared
# before the next question, and a keyboard that died at a question
# revives within ~2 minutes of waiting. Only armed once IRQ
# activity has been seen, so a missing IRQ line cannot cause
# rebinds while typing. Rebind runs backgrounded with a lock so a
# hung sysfs write cannot stall the watchdog loop.
cat > overlay/usr/bin/xmc10-kbd-watchdog <<'EOF2'
#!/bin/sh
log=/var/log/xmc10-kbd-watchdog.log
diag=/var/log/xmc10-diag.log
timeouts=0
resets=0
tick=0
last_irq=-1
idle_ticks=0
seen_irq=0
rebind_lock=/var/run/xmc10-rebinding
pm_off() {
    for f in /sys/bus/hid/devices/*/power/control \
             /sys/bus/i2c/devices/*/power/control \
             /sys/bus/platform/devices/*/power/control \
             /sys/bus/acpi/devices/*/power/control \
             /sys/bus/pci/devices/*/power/control; do
        [ -w "$f" ] && echo on > "$f" 2>/dev/null
    done
    for f in /sys/bus/hid/devices/*/power/autosuspend_delay_ms \
             /sys/bus/i2c/devices/*/power/autosuspend_delay_ms \
             /sys/bus/usb/devices/*/power/autosuspend_delay_ms; do
        [ -w "$f" ] && echo -1 > "$f" 2>/dev/null
    done
}
pm_off_all() {
    for f in $(find /sys/devices -name control 2>/dev/null); do
        case "$f" in */power/control)
            [ -w "$f" ] && echo on > "$f" 2>/dev/null ;;
        esac
    done
    for f in $(find /sys/devices -name autosuspend_delay_ms 2>/dev/null); do
        case "$f" in */power/autosuspend_delay_ms)
            [ -w "$f" ] && echo -1 > "$f" 2>/dev/null ;;
        esac
    done
}
irq_total() {
    awk '/MSFT1234/ {s+=$2+$3+$4+$5} END {print s+0}' \
        /proc/interrupts 2>/dev/null
}
rebind_kbd() {
    [ -e "$rebind_lock" ] && return
    : > "$rebind_lock"
    resets=$((resets+1))
    echo "$(date) re-binding I2C-HID ($1, reset $resets)" >> $log
    (
        echo "i2c-MSFT1234:00" > /sys/bus/i2c/drivers/i2c_hid_acpi/unbind 2>>$log
        sleep 1
        echo "i2c-MSFT1234:00" > /sys/bus/i2c/drivers/i2c_hid_acpi/bind 2>>$log
        rm -f "$rebind_lock"
    ) &
}
snapshot() {
    {
        echo "=== $(date) tick=$tick resets=$resets"
        grep -E 'soc_button|r8723|i2c_hid|hid_generic|intel_lpss|gpio' /proc/modules
        cat /proc/bus/input/devices 2>/dev/null | grep -E 'Name|Handlers'
        grep -iE 'MSFT|i2c|designware' /proc/interrupts 2>/dev/null
        for f in /sys/bus/hid/devices/*8566*/power/runtime_status \
                 /sys/bus/i2c/devices/i2c-MSFT1234:00/power/runtime_status; do
            [ -r "$f" ] && echo "$f: $(cat $f 2>/dev/null)"
        done
        dmesg 2>/dev/null | tail -20
    } >> $diag 2>&1
}
while :; do
    tick=$((tick+1))
    pm_off
    [ $((tick % 5)) -eq 0 ] && pm_off_all
    cur_irq=$(irq_total)
    [ "$cur_irq" -gt 0 ] 2>/dev/null && seen_irq=1
    if [ "$cur_irq" != "$last_irq" ]; then
        last_irq=$cur_irq
        idle_ticks=0
    else
        idle_ticks=$((idle_ticks+1))
    fi
    if [ "$seen_irq" = 1 ] && [ "$idle_ticks" -ge 60 ]; then
        idle_ticks=0
        rebind_kbd "no keyboard IRQ for 120s, silent-wedge prevention"
        snapshot
    fi
    if grep -q '^soc_button_array ' /proc/modules 2>/dev/null; then
        echo "$(date) soc_button_array loaded, removing" >> $log
        rmmod soc_button_array 2>>$log || modprobe -r soc_button_array 2>>$log || true
    fi
    if grep -q '^r8723bs ' /proc/modules 2>/dev/null; then
        echo "$(date) r8723bs loaded, removing" >> $log
        rmmod r8723bs 2>>$log || true
    fi
    for d in /sys/bus/hid/devices/*8566*; do
        [ -e "$d" ] || continue
        if [ ! -e "$d/driver" ]; then
            echo "$(date) HID keyboard $d unbound, binding hid-generic" >> $log
            echo "${d##*/}" > /sys/bus/hid/drivers/hid-generic/bind 2>>$log || true
        fi
    done
    # If the HID keyboard exists but its input device vanished,
    # re-bind I2C-HID even without a timeout in the log (silent wedge).
    if ls /sys/bus/hid/devices/*8566* >/dev/null 2>&1 && \
       ! grep -qi '8566' /proc/bus/input/devices 2>/dev/null && \
       [ "$resets" -lt 30 ]; then
        rebind_kbd "HID keyboard input device missing"
        snapshot
    fi
    n=$(dmesg 2>/dev/null | grep -c 'controller timed out')
    if [ "$n" -gt "$timeouts" ] && [ "$resets" -lt 30 ]; then
        timeouts=$n
        rebind_kbd "i2c timeouts=$n"
        snapshot
    fi
    [ $((tick % 15)) -eq 0 ] && snapshot
    sleep 2
done
EOF2
chmod 755 overlay/usr/bin/xmc10-kbd-watchdog
# Diagnostic log dump: from the d-i shell (Alt+F2, external keyboard
# if needed) run xmc10-dump-logs to copy logs to a FAT USB stick.
cat > overlay/usr/bin/xmc10-dump-logs <<'EOF2'
#!/bin/sh
mkdir -p /mnt/xmc10usb
for dev in /dev/sd[a-z][0-9] /dev/sd[a-z]; do
    [ -b "$dev" ] || continue
    if mount -t vfat "$dev" /mnt/xmc10usb 2>/dev/null; then
        d="/mnt/xmc10usb/xmc10-logs-$(date +%H%M%S)"
        mkdir -p "$d"
        cp /var/log/xmc10-kbd-watchdog.log /var/log/xmc10-diag.log \
           /var/log/syslog /var/log/dmesg "$d"/ 2>/dev/null
        dmesg > "$d/dmesg.txt" 2>/dev/null
        lsmod > "$d/lsmod.txt" 2>/dev/null
        cat /proc/bus/input/devices > "$d/input-devices.txt" 2>/dev/null
        cat /proc/interrupts > "$d/interrupts.txt" 2>/dev/null
        sync; umount /mnt/xmc10usb
        echo "logs written to $dev:$d"
        exit 0
    fi
done
echo "no FAT USB stick found; logs are in /var/log/xmc10-*.log" >&2
exit 1
EOF2
chmod 755 overlay/usr/bin/xmc10-dump-logs
xorriso -osirrox on -indev "$ISO_NAME" \
  -extract /install.amd/initrd.gz extract/initrd.gz \
  -extract /md5sum.txt extract/md5sum.txt >/dev/null 2>&1
chmod +w extract/initrd.gz extract/md5sum.txt
# Minimal start-udev: stock version runs a full `udevadm trigger
# --action=add`, loading every modalias module at boot. Replace it:
# explicit module loads for keyboard/eMMC/USB only, udev trigger
# limited to input/block/mmc/usb/hid, no acpi trigger (that is what
# can pull in soc_button_array and friends). Watchdog afterwards.
cat > overlay/usr/lib/debian-installer/start-udev <<'EOF'
#!/bin/sh
if [ -w /sys/kernel/uevent_helper ]; then
    echo > /sys/kernel/uevent_helper
fi
if ! grep -E -q "^[^[:space:]]+ /dev devtmpfs" /proc/mounts; then
    mount -n -o mode=0755 -t devtmpfs devtmpfs /dev
    [ ! -h /dev/fd ] && ln -s /proc/self/fd /dev/fd
    [ ! -h /dev/stdin ] && ln -s /proc/self/fd/0 /dev/stdin
    [ ! -h /dev/stdout ] && ln -s /proc/self/fd/1 /dev/stdout
    [ ! -h /dev/stderr ] && ln -s /proc/self/fd/2 /dev/stderr
fi
SYSTEMD_LOG_LEVEL=notice /usr/lib/systemd/systemd-udevd --daemon --resolve-names=never
for m in intel_lpss_acpi intel_lpss i2c_hid_acpi i2c_hid hid_generic evdev \
         xhci_pci ehci_pci ohci_pci uhci_hcd usb_storage uas sd_mod sr_mod \
         sdhci_acpi sdhci_pci mmc_block vfat fat isofs efivarfs; do
    modprobe "$m" 2>/dev/null || true
done
for s in input hid block mmc usb; do
    udevadm trigger --action=add --subsystem-match=$s 2>/dev/null || true
done
mkdir -p /dev/pts
mount -t devpts -o noexec,nosuid,gid=5,mode=0620 devpts /dev/pts 2>/dev/null || true
udevadm settle --timeout=10 2>/dev/null || true
# No console blanking / powerdown during install (long pkgsel phase
# with no typing; cmdline also has consoleblank=0).
setterm -blank 0 -powersave off -powerdown 0 > /dev/tty1 2>/dev/null || true
# Runtime PM off for every device from the start (watchdog keeps it
# off; parent PCI/GPIO/ACPI nodes of the I2C-HID chain included).
for f in $(find /sys/devices -name control 2>/dev/null); do
    case "$f" in */power/control)
        [ -w "$f" ] && echo on > "$f" 2>/dev/null ;;
    esac
done
nohup /usr/bin/xmc10-kbd-watchdog >/dev/null 2>&1 &
EOF
chmod 755 overlay/usr/lib/debian-installer/start-udev
# Minimal hw-detect: stock version depmods, runs update-dev (full
# udev trigger = every modalias module) and probes IDE/PCMCIA/etc.
# The built-in keyboard dies during/after that on this machine.
# Replace with explicit loads + limited trigger + the apt-install
# queue entries the stock script would add. Called by ethdetect
# (with a progress-title template arg) and disk-detect.
cat > overlay/usr/bin/hw-detect <<'EOF'
#!/bin/sh
. /usr/share/debconf/confmodule
PROGRESSBAR="${1:-hw-detect/detect_progress_step}"
db_progress START 0 100 "$PROGRESSBAR" 2>/dev/null || true
db_progress INFO hw-detect/detect_progress_step 2>/dev/null || true
if [ -x /sbin/depmod ]; then
    depmod -a > /dev/null 2>&1 || true
fi
for m in intel_lpss_acpi intel_lpss i2c_hid_acpi i2c_hid hid_generic evdev \
         xhci_pci ehci_pci ohci_pci uhci_hcd usb_storage uas sd_mod sr_mod \
         sdhci_acpi sdhci_pci mmc_block ahci nvme virtio_blk \
         vfat fat isofs efivarfs; do
    modprobe "$m" 2>/dev/null || true
done
for s in input hid block mmc usb; do
    udevadm trigger --action=add --subsystem-match=$s 2>/dev/null || true
done
udevadm settle --timeout=10 2>/dev/null || true
apt-install udev 2>/dev/null || true
apt-install pciutils 2>/dev/null || true
apt-install usbutils 2>/dev/null || true
apt-install eject 2>/dev/null || true
sysfs-update-devnames 2>/dev/null || true
db_progress SET 100 2>/dev/null || true
db_progress STOP 2>/dev/null || true
exit 0
EOF
chmod 755 overlay/usr/bin/hw-detect

PKGS="xfce4 xfce4-goodies lightdm xserver-xorg dbus-x11 network-manager network-manager-gnome wpasupplicant pipewire pipewire-pulse wireplumber alsa-utils pulseaudio-utils alsa-ucm-conf firmware-intel-sound firmware-sof-signed fcitx5 fcitx5-mozc fcitx5-frontend-gtk3 firefox-esr fonts-noto-cjk bluez blueman python3-tk python3-gi gir1.2-gtk-3.0 dkms build-essential linux-headers-amd64 i2c-tools zram-tools sudo openssh-server pavucontrol gnome-calculator xfce4-pulseaudio-plugin pkexec"

make_preseed() { # $1=outfile $2=manual|auto
# Manual entry starts with blank full-name/username/password fields
# (the installer asks; seen=false below). Only the full-auto test
# entry carries a test account, so it can run unattended; remove
# that entry (or change its credentials) before any distribution.
if [ "$2" = auto ]; then
    user_fullname='XMC10 User'; username='user'; user_password="${XMC10_TEST_PASSWORD:-}"
else
    user_fullname=''; username=''; user_password=''
fi
cat > "$1" <<EOF
# XMC10Linux preseed ($2).
d-i debian-installer/language string ja
d-i debian-installer/country string JP
d-i debian-installer/locale string ja_JP.UTF-8
d-i keyboard-configuration/xkb-keymap select jp
d-i netcfg/enable boolean false
d-i ethdetect/module_select select no ethernet card
d-i netcfg/get_hostname string xmc10
d-i netcfg/get_domain string local
d-i passwd/root-login boolean false
d-i passwd/user-fullname string $user_fullname
d-i passwd/username string $username
d-i passwd/user-password password $user_password
d-i passwd/user-password-again password $user_password
d-i clock-setup/utc boolean true
d-i time/zone string Asia/Tokyo
d-i partman-auto/method string regular
d-i partman-auto/expert_recipe string xmc10 :: 512 512 512 fat32 \$primary{ } \$bootable{ } method{ efi } format{ } . 1000 10000 -1 ext4 \$primary{ } method{ format } format{ } use_filesystem{ } filesystem{ ext4 } mountpoint{ / } .
d-i partman-partitioning/confirm_write_new_label boolean true
d-i partman/choose_partition select finish
d-i partman/confirm boolean true
d-i partman/confirm_nooverwrite boolean true
# No swap partition by design (zram instead): answer the
# "no swap, return to partitioning menu?" warning with No.
d-i partman-basicfilesystems/no_swap boolean false
d-i apt-setup/use_mirror boolean false
d-i apt-setup/cdrom/set-first boolean false
d-i apt-setup/cdrom/set-next boolean false
d-i apt-setup/cdrom/set-failed boolean false
d-i clock-setup/ntp boolean false
d-i hw-detect/load_firmware boolean false
d-i cdrom-detect/load_firmware boolean false
d-i console-setup/ask_detect boolean false
d-i partman-auto/choose_recipe select xmc10
tasksel tasksel/first multiselect standard
d-i pkgsel/upgrade select none
d-i pkgsel/update-policy select none
# No debconf questions after partitioning: popularity-contest (in
# the standard task) asked during pkgsel on the real machine while
# the keyboard was dead after the long no-typing phase, wedging the
# install. Answer it and every other target-side question here.
popularity-contest popularity-contest/participate boolean false
exim4-config exim4/dc_eximconfig_configtype select local
exim4-config exim4/dc_localdelivery select mbox format in /var/mail/
locales locales/default_environment_locale select en_US.UTF-8
locales locales/locales_to_be_generated multiselect en_US.UTF-8 UTF-8, ja_JP.UTF-8 UTF-8
tzdata tzdata/Areas select Asia
tzdata tzdata/Zones/Asia select Tokyo
console-setup console-setup/charmap47 select UTF-8
console-setup console-setup/codeset47 select Guess optimal character set
console-setup console-setup/fontface47 select Fixed
console-setup console-setup/fontsize-fb47 select 8x16
keyboard-configuration keyboard-configuration/modelcode string pc105
keyboard-configuration keyboard-configuration/layoutcode string jp
d-i grub-installer/only_debian boolean true
d-i grub-installer/with_other_os boolean true
d-i grub-installer/bootdev string default
d-i finish-install/reboot_in_progress note
d-i debian-installer/exit/poweroff boolean false
d-i preseed/late_command string cp -a /cdrom/xmc10 /target/opt/ && cp -a /cdrom/xmc10-pool /target/opt/ && in-target /bin/bash /opt/xmc10/setup.sh; true
EOF
if [ "$2" = auto ]; then
cat >> "$1" <<'EOF'
d-i partman-auto/disk string /dev/mmcblk0
EOF
else
# Manual entry: ask language/keyboard/hostname/user/password and
# partitioning confirmation; everything else follows the defaults.
cat >> "$1" <<'EOF'
d-i debian-installer/locale seen false
d-i keyboard-configuration/xkb-keymap seen false
d-i netcfg/get_hostname seen false
d-i passwd/user-fullname seen false
d-i passwd/username seen false
d-i passwd/user-password seen false
d-i passwd/user-password-again seen false
d-i partman-partitioning/confirm_write_new_label seen false
d-i partman/choose_partition seen false
d-i partman/confirm seen false
d-i partman/confirm_nooverwrite seen false
EOF
fi
}
make_preseed preseed.cfg manual
# Public build: no auto preseed at all (it carries the test account).
# Also drop stale auto artifacts from a previous test build in $WORK
# so nothing auto can leak into the public ISO by accident.
if [ "$PUBLIC" = 1 ]; then
  rm -f preseed-auto.cfg initrd-xmc10-auto.gz
else
  make_preseed preseed-auto.cfg auto
fi
# Embed preseed in the initrd (/preseed.cfg is loaded by
# S30initrd-preseed before the menu starts) so netcfg/ethdetect
# skipping is known before those menu items run. Two initrd
# variants: manual (asks) and auto (full-auto test). The CD copies
# of preseed*.cfg are kept for reference only; cmdline no longer
# uses preseed/file (avoids re-asking seen=false questions).
cp preseed.cfg overlay/preseed.cfg
(cd overlay && find . | cpio -o -H newc --owner=0:0 2>/dev/null | gzip -9n > ../overlay.cpio.gz)
cat extract/initrd.gz overlay.cpio.gz > initrd-xmc10-manual.gz
if [ "$PUBLIC" != 1 ]; then
cp preseed-auto.cfg overlay/preseed.cfg
(cd overlay && find . | cpio -o -H newc --owner=0:0 2>/dev/null | gzip -9n > ../overlay.cpio.gz)
cat extract/initrd.gz overlay.cpio.gz > initrd-xmc10-auto.gz
fi
rm -f overlay/preseed.cfg

cat > grub.cfg <<'EOF'
set timeout=15
set default=0
terminal_output console
set menu_color_normal=white/black
set menu_color_highlight=black/white

menuentry 'XMC10Linux install (manual)' {
    linux  /install.amd/vmlinuz module_blacklist=soc_button_array,r8723bs modprobe.blacklist=soc_button_array,r8723bs intel_idle.max_cstate=1 processor.max_cstate=1 pcie_aspm=off consoleblank=0 usbcore.autosuspend=-1 nomodeset ---
    initrd /install.amd/initrd-xmc10-manual.gz
}
EOF
if [ "$PUBLIC" != 1 ]; then
cat >> grub.cfg <<'EOF'
menuentry 'XMC10Linux FULL AUTO install test (ERASES eMMC /dev/mmcblk0, no confirmation)' {
    linux  /install.amd/vmlinuz auto=true priority=critical module_blacklist=soc_button_array,r8723bs modprobe.blacklist=soc_button_array,r8723bs intel_idle.max_cstate=1 processor.max_cstate=1 pcie_aspm=off consoleblank=0 usbcore.autosuspend=-1 nomodeset ---
    initrd /install.amd/initrd-xmc10-auto.gz
}
EOF
fi
cat > isolinux.cfg <<'EOF'
prompt 1
timeout 150
default manual
label manual
    kernel /install.amd/vmlinuz
    append module_blacklist=soc_button_array,r8723bs modprobe.blacklist=soc_button_array,r8723bs intel_idle.max_cstate=1 processor.max_cstate=1 pcie_aspm=off consoleblank=0 usbcore.autosuspend=-1 nomodeset initrd=/install.amd/initrd-xmc10-manual.gz ---
EOF
if [ "$PUBLIC" != 1 ]; then
cat >> isolinux.cfg <<'EOF'
label auto
    kernel /install.amd/vmlinuz
    append auto=true priority=critical module_blacklist=soc_button_array,r8723bs modprobe.blacklist=soc_button_array,r8723bs intel_idle.max_cstate=1 processor.max_cstate=1 pcie_aspm=off consoleblank=0 usbcore.autosuspend=-1 nomodeset initrd=/install.amd/initrd-xmc10-auto.gz ---
EOF
fi
if [ "$PUBLIC" = 1 ]; then
printf 'XMC10Linux (based on Debian 13.8.0 netinst)\n' > disk-info
else
printf 'XMC10Linux test build (based on Debian 13.8.0 netinst)\n' > disk-info
fi
# Replace stock Debian disc docs/branding at the ISO root with our own
# (trademark audit 2026-12-19: README.txt/html said "Official Debian",
# .disk/mkisofs carried the upstream Debian build command).
if [ "$PUBLIC" = 1 ]; then
cat > readme-txt <<'EOF'
XMC10Linux

Unofficial derivative based on Debian 13 (trixie); not affiliated
with or endorsed by the Debian project. Debian is a trademark of
Software in the Public Interest, Inc.

Offline installer for the XMC10 folding-keyboard notebook.
Boot and choose "XMC10Linux install (manual)".
The installer asks for language, keyboard, hostname, user name
and password, and for partitioning confirmation. Installing
erases the internal eMMC. No network connection is needed
during installation; set up Wi-Fi after the first boot.
EOF
printf 'XMC10Linux; see build-xmc10-iso.sh\n' > mkisofs-note
else
cat > readme-txt <<'EOF'
XMC10Linux test build

Unofficial derivative based on Debian 13 (trixie); not affiliated
with or endorsed by the Debian project. Debian is a trademark of
Software in the Public Interest, Inc.

Offline installer for the XMC10 folding-keyboard notebook.
Boot and choose "XMC10Linux install (manual)".
EOF
printf 'XMC10Linux test build; see build-xmc10-iso.sh\n' > mkisofs-note
fi
printf '<!DOCTYPE html><title>XMC10Linux</title><pre>\n%s\n</pre>\n' \
  "$(cat readme-txt)" > readme-html
cp extract/md5sum.txt md5sum.txt
update_md5() {
    local sum; sum=$(md5sum "$1" | cut -d' ' -f1)
    if grep -q "  \./$2\$" md5sum.txt; then
        sed -i "s|^[0-9a-f]*  \./$2\$|$sum  ./$2|" md5sum.txt
    else echo "$sum  ./$2" >> md5sum.txt; fi
}
update_md5 grub.cfg boot/grub/grub.cfg
update_md5 isolinux.cfg isolinux/isolinux.cfg
update_md5 preseed.cfg preseed.cfg
[ "$PUBLIC" = 1 ] || update_md5 preseed-auto.cfg preseed-auto.cfg
update_md5 initrd-xmc10-manual.gz install.amd/initrd-xmc10-manual.gz
[ "$PUBLIC" = 1 ] || update_md5 initrd-xmc10-auto.gz install.amd/initrd-xmc10-auto.gz
update_md5 disk-info .disk/info
update_md5 readme-txt README.txt
update_md5 readme-html README.html
update_md5 mkisofs-note .disk/mkisofs
# payload files into md5sum.txt too
(cd "$PAYLOAD" && find xmc10 -type f | sort) | while read -r f; do
    update_md5 "$PAYLOAD/$f" "$f"
done
# --- offline local pool -------------------------------------------------
rm -rf pool && mkdir pool
cp "$POOL_DEBS"/*.deb pool/
(cd pool && dpkg-scanpackages . /dev/null 2>/dev/null | gzip -9n > Packages.gz)
echo "pool: $(ls pool/*.deb | wc -l) debs, $(du -sh pool | cut -f1)"
(cd pool && find . -type f | sort) | while read -r f; do
    update_md5 "pool/${f#./}" "xmc10-pool/${f#./}"
done
rm -f "$OUT"
if [ "$PUBLIC" = 1 ]; then
  VOLID='XMC10LINUX'
  AUTO_MAPS=()
else
  VOLID='XMC10LINUX_TEST'
  AUTO_MAPS=(-map preseed-auto.cfg /preseed-auto.cfg
             -map initrd-xmc10-auto.gz /install.amd/initrd-xmc10-auto.gz)
fi
xorriso -indev "$ISO_NAME" -outdev "$OUT" \
  -boot_image any replay \
  -volid "$VOLID" \
  -map grub.cfg /boot/grub/grub.cfg \
  -map isolinux.cfg /isolinux/isolinux.cfg \
  -map preseed.cfg /preseed.cfg \
  "${AUTO_MAPS[@]}" \
  -map initrd-xmc10-manual.gz /install.amd/initrd-xmc10-manual.gz \
  -map disk-info /.disk/info \
  -map readme-txt /README.txt \
  -map readme-html /README.html \
  -map mkisofs-note /.disk/mkisofs \
  -map md5sum.txt /md5sum.txt \
  -map "$PAYLOAD/xmc10" /xmc10 \
  -map pool /xmc10-pool \
  2>&1 | tail -5
ls -lh "$OUT"; sha256sum "$OUT"; echo "DONE: $OUT"
