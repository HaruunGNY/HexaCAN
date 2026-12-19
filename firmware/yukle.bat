@echo off
chcp 65001 >nul
cd /d %~dp0
rem İki kanallı SLCAN yazılımını STM32F407 Discovery'ye ST-LINK ile yükler (kontak kapalı olsun).
rem Kullanım: yukle.bat [elf dosyası]   Verilmezse STM32CubeIDE derleme çıktısı Debug\obd2.elf kullanılır.
set ELF=%~1
if "%ELF%"=="" set ELF=Debug\obd2.elf
if not exist "%ELF%" (
  echo %ELF% bulunamadi. Once STM32CubeIDE ile derle ya da Releases'tan indirdigin .elf dosyasini ver.
  pause
  exit /b 1
)
"C:\Program Files\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe" -c port=SWD mode=UR -w "%ELF%" -v -rst
pause
