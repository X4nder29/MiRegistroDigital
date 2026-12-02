@echo off
REM ============================================================
REM  MiRegistroDigital - Publicar una version en GitHub Releases
REM
REM  Compila (.exe + instalador), genera ultima.json, sube con gh
REM  (solo con confirmacion) y verifica lo publicado.
REM
REM    installer\publicar.bat            compila + publica
REM    installer\publicar.bat --subir    sube lo ya compilado
REM
REM  Requisitos: .venv, Inno Setup 6, gh con sesion iniciada.
REM ============================================================
title MiRegistroDigital - Publicar
cd /d "%~dp0.."

if exist ".venv\Scripts\python.exe" (
    set PY=.venv\Scripts\python.exe
) else (
    set PY=python
)

%PY% installer\publicar.py %*
if errorlevel 1 (
    echo.
    echo  ERROR en la publicacion.
    pause & exit /b 1
)
echo.
pause
