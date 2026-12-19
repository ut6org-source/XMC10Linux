#!/bin/sh
# fcitx5 (XIM) をTkで使えるよう環境変数を補う
export GTK_IM_MODULE="${GTK_IM_MODULE:-fcitx}"
export QT_IM_MODULE="${QT_IM_MODULE:-fcitx}"
export XMODIFIERS="${XMODIFIERS:-@im=fcitx}"
export SDL_IM_MODULE="${SDL_IM_MODULE:-fcitx}"
exec python3 "$(dirname "$0")/memo.py" "$@"
