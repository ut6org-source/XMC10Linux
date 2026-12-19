# Third-party components

The original work in this repository is MIT-licensed (see LICENSE).
The following bundled components are third-party work and remain under
their own licenses. Their license notices are kept in the source files.

## In this repository (payload-src/)

- **rtw88** (`payload-src/xmc10/fixes/usr/src/rtw88-0.6/`)
  Realtek Wi-Fi driver, via the lwfinger/rtw88 DKMS tree.
  License: GPL-2.0 OR BSD-3-Clause (see SPDX identifiers in the sources).
- **kingjim-xmc10 HID driver**
  (`payload-src/xmc10/fixes/usr/src/kingjim-xmc10-1.0/`)
  Copyright (c) 2018 Takao Akaki. License: GPL-2.0 or later.
- **RTL8723B firmware** (`payload-src/xmc10/fixes/lib/firmware/rtw88/rtw8723b_fw.bin`)
  Realtek firmware binary, as distributed in linux-firmware.
  Redistribution follows the linux-firmware terms for Realtek firmware.

## In the ISO image only

- **Debian 13** packages (base system, Xfce, Firefox ESR, fcitx5/Mozc, etc.)
  Each package is under its own license, as documented in
  `/usr/share/doc/<package>/copyright` on the installed system.
  XMC10Linux is an unofficial derivative and is not affiliated with
  the Debian project.
