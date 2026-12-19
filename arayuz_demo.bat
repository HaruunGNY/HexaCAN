@echo off
chcp 65001 >nul
cd /d %~dp0
rem Araç olmadan deneme: 21.10.2026 kayıtlarıyla simülatör (iki hat)
python arayuz\sunucu.py --demo %*
pause
