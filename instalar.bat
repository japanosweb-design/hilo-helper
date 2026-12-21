@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Higher or Lower - instalacao ===

where py >nul 2>nul
if %errorlevel%==0 (set "PY=py -3") else (set "PY=python")
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo Python nao encontrado. Instale o Python 3.10 ou mais novo ^(python.org ou "scoop install python"^) e rode de novo.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Criando ambiente .venv ...
  %PY% -m venv .venv
  if errorlevel 1 goto erro
)
call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip >nul
echo Instalando bibliotecas ^(pode levar alguns minutos na primeira vez^) ...
pip install -r requirements.txt
if errorlevel 1 goto erro

echo.
echo Baixando a base de cartas e as imagens das dicas ...
python -m hol.dados
if errorlevel 1 goto erro

echo.
echo Tudo pronto. Agora espelhe o celular e rode iniciar.bat
pause
exit /b 0

:erro
echo.
echo Algo falhou acima. Copie a mensagem de erro e me mande.
pause
exit /b 1
