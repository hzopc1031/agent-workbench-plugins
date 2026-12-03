@echo off
rem Potential hot topics: manual run only (read-only public data, no posting, no schedule)
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
python "%~dp0hot_topics.py" %*
set CODE=%ERRORLEVEL%
echo exit_code=%CODE%
exit /b %CODE%
