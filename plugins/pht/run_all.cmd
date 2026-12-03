@echo off
rem Potential hot topics: step 1 + program shortlist + material packs (read-only, no posting, no schedule)
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
call "%~dp0run.cmd"
set CODE=%ERRORLEVEL%
if not "%CODE%"=="0" echo step1 failed exit_code=%CODE% & exit /b %CODE%
python "%~dp0shortlist.py" %*
set CODE=%ERRORLEVEL%
echo run_all exit_code=%CODE%
exit /b %CODE%
