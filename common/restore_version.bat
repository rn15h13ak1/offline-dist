@echo off
rem ===========================================================
rem  Put this folder back to a version imported before
rem  Double-click this file in the folder you cloned with
rem  "git clone", and choose a version from the list. It can also
rem  be given:
rem
rem    restore_version.bat [version]
rem    restore_version.bat 0.52.0
rem
rem  Only this folder changes. Nothing is written to the file
rem  server, so nobody else is affected. update.bat brings this
rem  folder to the latest version again.
rem
rem  An import made before versions were recorded shows "-": choose
rem  it by its contents (the 7 characters of the hash).
rem
rem  Files that git does not track (your settings, output,
rem  .venv\ ...) are never touched. When one of them has the same
rem  name as a file of that version, this stops.
rem
rem  Messages here are ASCII on purpose: this file must stay
rem  readable in any console code page.
rem ===========================================================
setlocal

pushd "%~dp0" || (
    echo [ERROR] Cannot enter the folder of this script.
    if "%~1"=="" pause
    exit /b 1
)

set RC=0
set WORK=
set "WANT=%~1"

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

rem Stop if tracked files were changed here. Exit code 1 means
rem changes; 2 or more means git could not read the folder (for
rem example "dubious ownership"), which is not a change.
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

rem update.bat follows main, so work only on main.
set BRANCH=
for /f "delims=" %%B in ('git symbolic-ref --quiet --short HEAD') do set "BRANCH=%%B"
if not "%BRANCH%"=="main" (
    echo [ERROR] This folder is not on the main branch. Nothing was changed.
    echo         Go back to it with:  git checkout main
    set RC=1
    goto :done
)

git fetch --quiet origin
if errorlevel 1 (
    echo.
    echo [NOTE] Cannot reach the file server. Going on with the versions
    echo        this folder already knows. Newer ones may be missing below.
    echo.
)
git rev-parse --verify --quiet refs/remotes/origin/main >nul
if errorlevel 1 goto :noimport

rem Commits made only here would be lost from main: stop.
git merge-base --is-ancestor HEAD refs/remotes/origin/main
if errorlevel 2 goto :readerror
if errorlevel 1 (
    echo [ERROR] This folder has commits that are not on the file server:
    git --no-pager log --oneline refs/remotes/origin/main..HEAD
    echo.
    echo         Going back would lose them, so nothing was changed.
    set RC=1
    goto :done
)

rem Everything temporary goes in one folder, removed at the end.
set "WORK=%TEMP%\offline-restore-%RANDOM%%RANDOM%"
mkdir "%WORK%" || ( set "WORK=" & set RC=1& goto :done )
set "LIST=%WORK%\list.txt"
set "HERE=%WORK%\here.txt"
set "PATCH=%WORK%\added.patch"
set "BLOCK=%WORK%\block.txt"

rem One line per import, newest first: commit, date, i + contents,
rem v + version. The letters keep the columns when a value is empty.
rem It goes through a file, not "for /f" on the command, so that cmd
rem does not read the format a second time. The first import seen from
rem HEAD is the version now.
git log --grep=Offline-Import: --date=short --format="%%H %%cd i%%(trailers:key=Offline-Import,valueonly,separator=%%x2C) v%%(trailers:key=Offline-Version,valueonly,separator=%%x2C)" refs/remotes/origin/main >"%LIST%"
if errorlevel 1 goto :readerror
git log --grep=Offline-Import: --date=short --format="%%H %%cd i%%(trailers:key=Offline-Import,valueonly,separator=%%x2C) v%%(trailers:key=Offline-Version,valueonly,separator=%%x2C)" HEAD >"%HERE%"
if errorlevel 1 goto :readerror
set NOW=
for /f "usebackq tokens=1-4" %%A in ("%HERE%") do if not defined NOW if not "%%C"=="i" set "NOW=%%A"
echo Versions, newest first (* is the version in this folder):
echo.
echo     Date        Contents  Version
set LISTED=
for /f "usebackq tokens=1-4" %%A in ("%LIST%") do call :row "%%A" "%%B" "%%C" "%%D"
if not defined LISTED goto :noimport
echo.

rem The version: the argument, or ask. A leading v is allowed.
if defined WANT goto :havewant
set /p "WANT=Version or contents to go to (Enter to stop): "
:havewant
if defined WANT set "WANT=%WANT:"=%"
call :trim WANT
if not defined WANT goto :stopped
if /i "%WANT:~0,1%"=="v" set "WANT=%WANT:~1%"
if not defined WANT goto :stopped
set "CHECK=%WANT%"
call :plain || goto :notfound

rem The newest one that is exactly the same, not a part of it.
set TARGET=
for /f "usebackq tokens=1-4" %%A in ("%LIST%") do if not defined TARGET call :match "%%A" "%%C" "%%D"
if not defined TARGET goto :notfound

rem Exit code 1 means the files differ; 2 or more is an error.
git diff-tree --quiet HEAD %TARGET%
if errorlevel 2 goto :readerror
if not errorlevel 1 (
    echo [OK] The files are already the same as that version. Nothing to do.
    goto :done
)

rem "git reset --keep" silently overwrites a file ignored by git when
rem that version has a file of the same name. Find such files first:
rem a temporary index gets only the files to be added, then
rem "diff-files" lists those already here, and "ls-files --killed" the
rem files and folders in the way of a folder or a file.
git diff-tree --quiet -r --no-renames --diff-filter=A HEAD %TARGET%
if errorlevel 2 goto :readerror
if not errorlevel 1 goto :clear
git diff-tree -r -p --binary --no-renames --no-ext-diff --diff-filter=A HEAD %TARGET% >"%PATCH%"
if errorlevel 1 goto :readerror
set "GIT_INDEX_FILE=%WORK%\index"
git apply --cached --whitespace=nowarn "%PATCH%"
if errorlevel 1 goto :readerror
git diff-files --name-only --diff-filter=d >"%BLOCK%"
if errorlevel 1 goto :readerror
git ls-files --killed >>"%BLOCK%"
if errorlevel 1 goto :readerror
for %%F in ("%BLOCK%") do if not "%%~zF"=="0" goto :blocked
set GIT_INDEX_FILE=
:clear

echo Changes to go to %SHOW%:
echo.
git --no-pager diff --stat HEAD %TARGET%
echo.
echo [NOTE] Only this folder changes. Every file git tracks goes to that
echo        import, config.example.yaml too. Files that git does not
echo        track (your settings, output, .venv\ ...) stay as they are.
set ANS=
set /p "ANS=Type Y to go to that version, or Enter to stop: "
call :isyes || goto :stopped

rmdir /s /q "%WORK%"
set WORK=

rem "git reset" may replace or remove this very file. cmd reads a .bat
rem from the disk line by line, so after that it would go on reading
rem the new file at the old position and run a broken line. Everything
rem from here on is one block: cmd reads the whole block before running
rem it, and the block ends the script without reading the file again.
rem So inside it, use no goto, no call :label and no variable that
rem changes there. TARGET and SHOW have no ")", which would end it.
(
    git reset --quiet --keep %TARGET%
    if errorlevel 1 (
        echo.
        echo [ERROR] Git could not go to that version. See its message above.
        echo         If a file is in use, close the program that uses it.
        echo         If this says next time that files were changed,
        echo         double-click undo_changes.bat, then run this again.
        popd
        echo.
        echo [exit code 1]
        if "%~1"=="" pause
        exit /b 1
    )
    echo.
    echo [OK] This folder is now %SHOW%.
    echo      To go to the latest version again, double-click update.bat.
    echo      update_all.bat also updates this folder to the latest.
    if not exist "restore_version.bat" (
        echo      That version has no restore_version.bat. It comes back
        echo      with update.bat.
    )
    popd
    if "%~1"=="" pause
    exit /b 0
)

rem Only what stops before "git reset" comes here; the file is unchanged.
:stopped
echo Stopped. Nothing was changed.
goto :done

:noimport
echo [ERROR] No import is recorded in the history of this folder.
set RC=1
goto :done

:readerror
echo [ERROR] Git could not read the history. Nothing was changed.
set RC=1
goto :done

:notfound
echo [ERROR] That version is not in the list. Nothing was changed.
set RC=1
goto :done

:blocked
echo [ERROR] These are in the way of files of that version, and would be
echo         overwritten:
git -c core.quotepath=false diff-files --name-only --diff-filter=d
git -c core.quotepath=false ls-files --killed
echo.
echo         Nothing was changed. Move them out of this folder and try
echo         again.
set RC=1

:done
set GIT_INDEX_FILE=
if defined WORK if exist "%WORK%" rmdir /s /q "%WORK%"
popd
if not "%RC%"=="0" echo.& echo [exit code %RC%]

rem Pause only when double-clicked. With an argument the caller owns
rem the console.
if "%~1"=="" pause
exit /b %RC%

rem -----------------------------------------------------------
rem  :row "<commit>" "<date>" "i<contents>" "v<version>"
rem  Show one import
rem -----------------------------------------------------------
:row
set "I=%~3"
set "V=%~4"
set "I=%I:~1%"
set "V=%V:~1%"
if not defined I exit /b 0
if not defined V set "V=-"
set "MARK= "
if "%~1"=="%NOW%" set "MARK=*"
set LISTED=1
echo  %MARK%  %~2  %I%   %V%
exit /b 0

rem -----------------------------------------------------------
rem  :match "<commit>" "i<contents>" "v<version>"
rem  Sets TARGET and SHOW when WANT is this version or contents
rem -----------------------------------------------------------
:match
set "I=%~2"
set "V=%~3"
set "I=%I:~1%"
set "V=%V:~1%"
if not defined I exit /b 0
rem SHOW is used inside the last block, so take only plain characters.
set "CHECK=%I%%V%"
call :plain || exit /b 0
if /i "%I%"=="%WANT%" set "TARGET=%~1"
if /i "%V%"=="%WANT%" set "TARGET=%~1"
if not defined TARGET exit /b 0
set "SHOW=%I%"
if defined V set "SHOW=%V% [%I%]"
exit /b 0

rem  :plain  Errorlevel 1 when CHECK has any character but letters,
rem  digits, ".", "_" and "-". With all of those as delimiters, only
rem  another character leaves a token.
:plain
for /f "eol=. delims=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-" %%X in ("%CHECK%") do exit /b 1
exit /b 0

rem  :isyes  Errorlevel 0 when ANS is Y or YES
:isyes
if /i "%ANS%"=="y" exit /b 0
if /i "%ANS%"=="yes" exit /b 0
exit /b 1

rem  :trim <name>  Drop spaces and tabs at both ends of a variable
:trim
setlocal EnableDelayedExpansion
set "T=!%1!"
:trimhead
if not defined T goto :trimend
if "!T:~0,1!"==" " ( set "T=!T:~1!" & goto :trimhead )
if "!T:~0,1!"=="	" ( set "T=!T:~1!" & goto :trimhead )
:trimtail
if not defined T goto :trimend
if "!T:~-1!"==" " ( set "T=!T:~0,-1!" & goto :trimtail )
if "!T:~-1!"=="	" ( set "T=!T:~0,-1!" & goto :trimtail )
:trimend
endlocal & set "%1=%T%"
exit /b 0
