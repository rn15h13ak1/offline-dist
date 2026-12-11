@echo off
rem ===========================================================
rem  Update this tool from the file server
rem  Double-click this file in the folder you cloned with
rem  "git clone". It runs "git pull --ff-only".
rem  Files that git does not track (your settings, output,
rem  .venv\ ...) are never touched.
rem
rem  Messages here are ASCII on purpose: this file must stay
rem  readable in any console code page.
rem ===========================================================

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

if not exist ".git" (
    echo [ERROR] This folder was not made by "git clone".
    echo         See the section on the file server in README.md.
    set RC=1
    goto :done
)

rem Stop before pulling if tracked files were changed here, so that
rem nothing is overwritten or half-merged. The exit code tells it, so
rem no "for /f" is needed (inside it, "=" would turn into a space).
rem Exit code 1 means changes; 2 or more means git could not read the
rem folder (for example "dubious ownership"), which is not a change.
git diff --quiet HEAD --
if errorlevel 2 (
    echo.
    echo [ERROR] Git could not read this folder. Nothing was changed.
    echo         If git says "dubious ownership", run the command that
    echo         git shows ^(git config --global --add safe.directory ...^)
    echo         and try again.
    set RC=1
    goto :done
)
if errorlevel 1 (
    echo [ERROR] These files were changed in this folder:
    git status --short --untracked-files=no
    echo.
    echo         To back them up and undo them, double-click
    echo         undo_changes.bat ^(copies them to backup\ first^),
    echo         then run this again.
    set RC=1
    goto :done
)

rem "git pull" may replace this very file. cmd reads a .bat from the
rem disk line by line, so after the pull it would go on reading the
rem new file at the old position and run a broken line. Everything
rem from here on is one block: cmd reads the whole block before
rem running it, and the block ends the script without reading the
rem file again. So inside it, use no %RC%, no goto and no call :label.
(
    git pull --ff-only
    if errorlevel 1 (
        echo.
        echo [ERROR] Update failed. Nothing was changed.
        echo         If git says "dubious ownership", run the command that
        echo         git shows ^(git config --global --add safe.directory ...^)
        echo         and try again.
        echo         If git says "untracked working tree files would be
        echo         overwritten", a file you put in this folder has the
        echo         same name as a file in the new version. Move that file
        echo         out of this folder and try again.
        popd
        echo.
        echo [exit code 1]
        if "%~1"=="" pause
        exit /b 1
    )
    echo.
    echo [OK] Updated.
    popd
    if "%~1"=="" pause
    exit /b 0
)

rem Only the checks before "git pull" come here; the file is unchanged.
:done
popd
if not "%RC%"=="0" echo.& echo [exit code %RC%]

rem Pause only when double-clicked. With arguments this runs unattended,
rem where pause would wait forever.
if "%~1"=="" pause
exit /b %RC%
