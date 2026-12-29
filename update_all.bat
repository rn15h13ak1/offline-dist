@echo off
rem ===========================================================
rem  Update many tools at once. Put this file in the folder where
rem  the tools were cloned side by side, and double-click it:
rem
rem    C:\tools\update_all.bat
rem    C:\tools\docmold\         (git clone)
rem    C:\tools\file_sync_checker\     (git clone)
rem
rem  Runs update.bat of each folder next to it that has .git,
rem  update.bat and undo_changes.bat. When some of them fail,
rem  lists them and asks Y. With Y, runs undo_changes.bat of each
rem  (it copies the changed files to backup\<date-time>\ in that
rem  folder first, then undoes them), and runs update.bat again.
rem
rem  A tool that has both stop-NAME.bat and NAME.bat in its folder
rem  is stopped just before its update, and started again at the
rem  end if it was running. A tool that cannot be stopped (it may
rem  be in the middle of its work) is not updated. The others are
rem  still updated, and the exit code is 1.
rem    stop-NAME.bat is called with --no-ask and STOP_TELL=1.
rem    Exit code: 0 = stopped, 3 = was not running from the
rem    beginning, anything else = still running.
rem
rem  This file is not in the clones, so update.bat does not renew
rem  it. Replace it by hand when a new one is out.
rem
rem  With tool names as arguments, only those are updated:
rem    update_all.bat docmold file_sync_checker
rem
rem  With BAT_NO_ASK=1 in the environment, it does not ask Y: nothing is
rem  undone, and what was stopped is started again. It ends without
rem  waiting for a key when all went well. On a failure the exit code
rem  is 1, and it waits for a key once, at the end, so that the window
rem  stays open to read.
rem
rem  Messages here are ASCII on purpose: this file must stay
rem  readable in any console code page.
rem ===========================================================
setlocal

rem Take BAT_NO_ASK into a variable of this file, and clear it, so that
rem it is not passed on to the .bat files and tools started from here.
set UA_NO_ASK=
if "%BAT_NO_ASK%"=="1" set UA_NO_ASK=1
set BAT_NO_ASK=

pushd "%~dp0" || (
    echo [ERROR] Cannot enter the folder of this script.
    pause
    exit /b 1
)

set RC=0
git --version >nul 2>&1 || (
    echo [ERROR] Git was not found. Install Git for Windows.
    set RC=1
    goto :done
)

set TOOLS=
set BAD=
if "%~1"=="" (
    for /d %%D in (*) do call :find "%%~nxD"
) else (
    for %%T in (%*) do call :named "%%~T"
)
if defined BAD (
    echo.
    echo [STOP] Nothing was changed.
    set RC=1
    goto :done
)
if not defined TOOLS (
    echo [STOP] No tool with update.bat is in this folder.
    echo        Put update_all.bat next to the folders of the tools.
    set RC=1
    goto :done
)

rem From here on, every path must go through :restart. Otherwise a
rem tool that was stopped would stay stopped.
set DONE_OK=
set DONE_NG=
set UNDO_NG=
set UA_SKIP=
set UA_START_NG=
set UA_COUNT=0
for %%T in (%TOOLS%) do call :one %%T

if not defined DONE_NG goto :restart
rem Nobody is there to answer: the same as N.
if defined UA_NO_ASK goto :restart
set "RETRY=%DONE_NG%"
echo.
echo ===========================================================
echo  Update failed:%RETRY%
echo ===========================================================
echo  When files of a tool were changed in its folder, update.bat
echo  stops. With Y, for each tool above, the changed files are
echo  copied to backup\^<date-time^>\ in its folder, undone, and
echo  update.bat is run again. Files that git does not track
echo  ^(settings, .venv\ ...^) are not touched.
if not "%UA_COUNT%"=="0" echo  The tools that were stopped start after you answer.
echo.
set ANS=
set /p "ANS=Back up, undo and update again? [Y/N]: "
rem A quotation mark in the answer would break the "if" below.
if defined ANS set "ANS=%ANS:"=%"
if /i not "%ANS%"=="Y" if /i not "%ANS%"=="YES" goto :restart

set DONE_NG=
for %%T in (%RETRY%) do call :undo %%T

rem Start what was stopped, even when its update failed: then the
rem version before the update runs.
:restart
for /l %%I in (1,1,%UA_COUNT%) do call :start %%I

echo.
echo ===========================================================
if defined DONE_OK echo [OK]   %DONE_OK%
if defined UNDO_NG echo [NG]   %UNDO_NG%  ^(could not undo^)
if defined DONE_NG echo [NG]   %DONE_NG%
if defined UA_SKIP echo [SKIP] %UA_SKIP%  ^(could not stop, not updated^)
if defined UA_START_NG echo [NG]   %UA_START_NG%  ^(stopped, but could not start again^)
echo ===========================================================
rem The .bat files called above may have changed RC.
set RC=0
if defined DONE_NG set RC=1
if defined UNDO_NG set RC=1
if defined UA_SKIP set RC=1
if defined UA_START_NG set RC=1
goto :done

:done
popd
if not "%RC%"=="0" echo.& echo [exit code %RC%]
rem With BAT_NO_ASK=1, wait only on a failure, so that it can be read.
if defined UA_NO_ASK if "%RC%"=="0" exit /b 0
pause
exit /b %RC%

rem -----------------------------------------------------------
rem  :find "<folder>"  Take the folder when it is a cloned tool
rem -----------------------------------------------------------
:find
if not exist "%~1\.git" exit /b 0
if not exist "%~1\update.bat" exit /b 0
if not exist "%~1\undo_changes.bat" exit /b 0
rem Names are passed in a "for" list, so a space would split them.
set "N=%~1"
if not "%N: =%"=="%N%" (
    echo [SKIP] %~1  ^(a space in the folder name^)
    exit /b 0
)
set "TOOLS=%TOOLS% %~1"
exit /b 0

rem  :named "<tool>"  A tool given as an argument
:named
if not exist "%~1\update.bat" (
    echo [ERROR] %~1\update.bat is not in this folder.
    set BAD=1
    exit /b 0
)
call :find "%~1"
exit /b 0

rem -----------------------------------------------------------
rem  :one <tool>  Stop one tool if it can be stopped, and update it
rem
rem  :undo also calls :update, so the stop is here and not there.
rem  The names start with UA_ so that they do not hide a variable
rem  that came from outside and that the tools read.
rem -----------------------------------------------------------
:one
call :pairs %1
if not "%UA_PAIRS%"=="1" goto :one_update
call :stop %1
if "%UA_STOP%"=="ng" (
    echo.
    echo [SKIP] %~1  ^(could not stop, not updated^)
    set "UA_SKIP=%UA_SKIP% %~1"
    exit /b 0
)
:one_update
call :update %1
exit /b 0

rem -----------------------------------------------------------
rem  :pairs <tool>  Count the pairs of stop-NAME.bat and NAME.bat.
rem  UA_PAIRS = how many, UA_APP = NAME of the last one
rem -----------------------------------------------------------
:pairs
set UA_PAIRS=0
set UA_APP=
rem cmd cannot start in a \\server\share folder, so a tool there could
rem not be started again. Do not stop it.
set "UA_HERE=%~dp0"
if "%UA_HERE:~0,2%"=="\\" exit /b 0
for %%F in ("%~1\stop-*.bat") do (
    set "UA_FILE=%%~nF"
    if /i "%%~xF"==".bat" call :pair %1
)
exit /b 0

rem  :pair <tool>  Look at one stop-NAME.bat (UA_FILE, without .bat)
:pair
set "UA_NAME=%UA_FILE:~5%"
if not defined UA_NAME exit /b 0
if not exist "%~1\%UA_NAME%.bat" exit /b 0
rem Take only names that "call" and "cmd /c" read as they are. Any
rem character left after these delimiters is one that they may not.
set UA_ODD=
for /f "eol=A delims=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.- " %%C in ("%UA_NAME%") do set UA_ODD=1
if defined UA_ODD exit /b 0
set /a UA_PAIRS+=1
set "UA_APP=%UA_NAME%"
exit /b 0

rem -----------------------------------------------------------
rem  :stop <tool>  Stop UA_APP, and remember it to start it again.
rem  UA_STOP = ok (stopped), idle (was not running) or ng
rem -----------------------------------------------------------
:stop
echo.
echo Stopping %UA_APP% ...
set UA_STOP=ng
set STOP_TELL=1
call "%~dp0%~1\stop-%UA_APP%.bat" --no-ask
rem "if errorlevel N" means N or more, so each test has both ends.
if errorlevel 0 if not errorlevel 1 set UA_STOP=ok
if errorlevel 3 if not errorlevel 4 set UA_STOP=idle
rem Do not pass it on to the tools that are started later.
set STOP_TELL=
if not "%UA_STOP%"=="ok" exit /b 0
set /a UA_COUNT+=1
set "UA_DIR_%UA_COUNT%=%~1"
set "UA_APP_%UA_COUNT%=%UA_APP%"
exit /b 0

rem -----------------------------------------------------------
rem  :start <number>  Start one of the tools that were stopped
rem -----------------------------------------------------------
:start
call set "UA_DIR=%%UA_DIR_%1%%"
call set "UA_APP=%%UA_APP_%1%%"
if not exist "%UA_DIR%\%UA_APP%.bat" (
    set "UA_START_NG=%UA_START_NG% %UA_DIR%"
    exit /b 0
)
echo.
echo Starting %UA_APP% ...
start "%UA_APP%" /D "%~dp0%UA_DIR%" cmd /c "%UA_APP%.bat"
exit /b 0

rem -----------------------------------------------------------
rem  :update <tool>  Run update.bat of one tool
rem -----------------------------------------------------------
:update
echo.
echo ===========================================================
echo  %~1
echo ===========================================================
rem With an argument, update.bat does not pause, except when it cannot
rem enter its folder. From nul, that pause does not wait either: the
rem others are updated first, and the only wait is at the end.
set UA_STDIN=
if defined UA_NO_ASK set "UA_STDIN=<nul"
call "%~dp0%~1\update.bat" unattended %UA_STDIN%
if errorlevel 1 (
    set "DONE_NG=%DONE_NG% %~1"
) else (
    set "DONE_OK=%DONE_OK% %~1"
)
exit /b 0

rem -----------------------------------------------------------
rem  :undo <tool>  Back up and undo the changes, then update again
rem -----------------------------------------------------------
:undo
echo.
echo ===========================================================
echo  %~1  ^(undo_changes^)
echo ===========================================================
rem --yes: no question and no pause. It backs up before undoing.
call "%~dp0%~1\undo_changes.bat" --yes
if errorlevel 1 (
    set "UNDO_NG=%UNDO_NG% %~1"
    exit /b 0
)
call :update %1
exit /b 0
