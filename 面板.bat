@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 领券中心 · 手动面板
"D:\Program Files\Python37\python.exe" -u panel.py
pause
