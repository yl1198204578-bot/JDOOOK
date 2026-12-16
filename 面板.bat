@echo off
chcp 65001 >nul
cd /d "%~dp0"
title JDOOK Panel
set HTTP_PROXY=
set HTTPS_PROXY=
set ALL_PROXY=
"D:\Program Files\Python37\python.exe" -u panel.py
pause
