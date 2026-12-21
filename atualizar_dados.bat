@echo off
chcp 65001 >nul
cd /d "%~dp0"
call ".venv\Scripts\activate.bat"
rem Use "atualizar_dados.bat --tudo" para baixar de novo tambem a base grande.
python -m hol.dados %*
pause
