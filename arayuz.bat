@echo off
chcp 65001 >nul
cd /d %~dp0
rem HexaCAN arayüzü: adaptörü (ilk FTDI seri port) bulur, tarayıcıyı açar. Kapatmak için bu pencerede Ctrl+C.
python arayuz\sunucu.py %*
pause
