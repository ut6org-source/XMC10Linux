# staging r8723bs へ戻す手順
sudo rm /etc/modprobe.d/blacklist-r8723bs.conf
sudo modprobe -r rtw_8723bs rtw_sdio rtw_8723b rtw_core 2>/dev/null
sudo modprobe r8723bs
# 完全削除する場合: sudo dkms remove -m rtw88 -v 0.6 --all
