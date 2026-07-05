@echo off
title YouTube Transcript Generator
cd /d "%~dp0YouTube Transcript Generator"

REM Make sure the required library is installed (quiet, only if missing)
py -c "import yt_dlp" 1>nul 2>nul
if errorlevel 1 (
    echo Installing required components, please wait...
    py -m pip install --quiet --upgrade yt-dlp
)

py "transcript_generator.py"
