@echo off
cd /d "%~dp0"
title SmartStudent - Codex
echo Keep this window open. Ctrl+C stops the reader.
".venv\Scripts\python.exe" -X utf8 -m smartstudent.lecture_reader
if errorlevel 1 pause
