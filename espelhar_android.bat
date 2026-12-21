@echo off
rem Espelha o Android numa janela chamada MADFUT (o ajudante procura esse titulo).
rem Requer scrcpy instalado:  scoop install scrcpy adb   ou   winget install --exact Genymobile.scrcpy
scrcpy --window-title=MADFUT --stay-awake
if errorlevel 1 pause
