# メモ用テキストエディタ

専用メモ機風の見た目: 白背景に黒文字、編集領域は画面いっぱい、明朝の本文、
下部に黒いステータスバー (ファイル名・保存状態 / 文字数・行数 /
IME状態・バッテリー・時刻)。メニューもツールバーもなし。
起動即書ける、自動保存つき (Python + GTK3)。

漢字変換中の文字列はカーソル位置に下線付きでインライン表示される。
Tk版 (`memo-tk.py` に残してある) はXIM経由で、Tkが
XIMPreeditCallbacks (オンザスポット) に対応していないため、
fcitx5側で `UseOnTheSpot=True` にしても変換中文字列は
候補ポップアップ側にしか出なかった。そのためGTK3 +
fcitx5のIMモジュール (`GTK_IM_MODULE=fcitx`) に移行した。

- 起動: ランチャーの「メモ」または `~/memo-editor/run.sh`
- 依存: `python3-gi`, `gir1.2-gtk-3.0`, `fcitx5-frontend-gtk3`
  (ディストリ化の際はパッケージリストに入れること)
- 画面: タイトルバーなしで作業領域いっぱい (パネルは見えたまま、
  ウィンドウ一覧にも出る)。F11で全画面
- 自動保存: 3秒ごとに `~/memo/YYYYMMDD-HHMMSS.txt` へ保存
- キー: Ctrl+S 保存 / Ctrl+N 新規 / Ctrl+O ファイル一覧 /
  Ctrl+F 検索 / Ctrl+Z 取り消し / Ctrl+Shift+Z やり直し /
  F11 全画面 / Ctrl+± 文字サイズ / Ctrl+Q 終了
- 文字サイズは `~/.config/memo-editor/settings.json` に保存
