@echo off
chcp 65001 >nul
cd /d %~dp0
rem Punto Evo CAN arayüzü: adaptörü (COM23 ya da ilk FTDI) bulur, tarayıcıyı açar. Kapatmak için bu pencerede Ctrl+C.
python arayuz\sunucu.py %*
pause
