@echo off
chcp 65001 >nul
title Texto a Imagen
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Falta la instalacion. Sigue el apartado "Instalar" de README.md
  pause
  exit /b 1
)
.venv\Scripts\python.exe app.py %*
pause
