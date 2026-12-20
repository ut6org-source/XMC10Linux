# XMC10Linux 公開版ISO v1.0.1

キングジム PORTABOOK (XMC10) 専用 Linux「XMC10Linux」の公開版ISOです。

- ファイル: `xmc10linux.iso`（2,055,864,320 bytes）
- SHA-256: `b2e4ccda44af9096687ac86454af1d9f540d43baa09f796074cad97812bbd46d`
- インストール: 手動のみ、オフライン完結（ネットワーク不要）
- 実機テスト: v1.0.0 ISOは2026-12-19に内蔵キーボードだけで
  インストール完走・起動確認済み

## v1.0.1 の変更点

- ログイン画面（lightdm greeter）の壁紙が desktop-base の
  「debian 13」ロゴ壁紙になっていたのを修正。自作壁紙
  （XMC10Linux）を同梱し、greeter設定で固定した。
  デスクトップ壁紙の既定も同じ画像にした。
- パネルの MENU ボタン: ランチャーが他アプリの背面にある時に
  押すと隠れてしまっていたのを修正。背面なら前面化して
  アクティブにし、最前面の時だけ隠す。
- モニタ明るさ調整が効かなかったのを修正（真因は pkexec 不在で
  xfpm の backlight helper が起動できなかったこと。pkexec を追加。
  あわせて acpi_backlight=native
  で intel_backlight に固定、brightness への video グループ
  書込権限 udev ルール、xfpm backlight helper の polkit 許可、
  明るさキー処理を有効化）。
- それ以外の変更なし。この版の実機インストール確認はこれから。

インストールは内蔵ストレージを書き換えます。自己責任で、
大事なデータは先に退避してください。

自作部分は MIT License。同梱ソフトウェアはそれぞれのライセンスに従います。
XMC10Linux は Debian ベースの非公式派生であり、Debian プロジェクトとは
関係ありません。
