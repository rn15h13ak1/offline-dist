@echo off
rem ===========================================================
rem  Put one tool back to a version imported before. Keep this file
rem  in the same folder as import_all.bat, and double-click it. The
rem  tool and the version are asked, or can be given:
rem
rem    restore_version.bat [tool [version]]
rem    restore_version.bat docmold 0.52.0
rem
rem  The folder of the Git repositories is read from import_all.txt
rem  (asked when it is not there). Lists the imports recorded in
rem  <folder>\<tool>.git, newest first. An import made before versions
rem  were recorded shows "-": choose it by its contents (the 7
rem  characters of the hash).
rem
rem  The files of that import are committed again on top of main, as
rem  one new commit. The history is not rewritten, so any other
rem  version, newer ones too, can be restored or imported later.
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
set "TOOL=%~1"
set "WANT=%~2"

git --version >nul 2>&1 || (
    echo [ERROR] Git was not found. Install Git for Windows.
    set RC=1
    goto :done
)

rem Read the definition as UTF-8, so a folder name in Japanese is
rem read right. The code page is set back right after.
set ROOT=
set TOOLS=
set BAD=
set "DEF=%~dp0import_all.txt"
if not exist "%DEF%" goto :nodef
set CP=
for /f "tokens=2 delims=:" %%C in ('chcp') do set "CP=%%C"
chcp 65001 >nul 2>&1
for /f "usebackq eol=# tokens=1,* delims==" %%A in ("%DEF%") do call :defline "%%A" "%%B"
if defined CP chcp %CP% >nul 2>&1
if defined BAD (
    echo.
    echo [STOP] Fix the lines above in import_all.txt. Nothing was changed.
    set RC=1
    goto :done
)
:nodef

rem The tool: the argument, or ask.
if defined TOOL goto :havetool
if defined TOOLS echo Tools in import_all.txt:%TOOLS%
set /p "TOOL=Tool (Enter to stop): "
:havetool
if defined TOOL set "TOOL=%TOOL:"=%"
call :trim TOOL
if not defined TOOL goto :stopped
set "CHECK=%TOOL%"
call :plain || (
    echo [ERROR] A tool name has only letters, digits, ".", "_" and "-".
    set RC=1
    goto :done
)

rem The folder of the Git repositories: import_all.txt, or ask.
call set "R=%%ROOT_%TOOL%%%"
if not defined R set "R=%ROOT%"
if defined R goto :haveroot
call :askroot
if not defined R goto :stopped
goto :gotroot
:haveroot
call :cleanroot
if exist "%R%\" goto :gotroot
echo [ERROR] Folder not found: %R%
set RC=1
goto :done
:gotroot

set "REMOTE=%R%\%TOOL%.git"
rem Show the path here: inside a block, a ")" in it would end the block.
echo Repository: %REMOTE%
if not exist "%REMOTE%\HEAD" (
    echo [ERROR] This repository does not exist.
    set RC=1
    goto :done
)

rem Everything temporary goes in one folder, removed at the end.
set "WORK=%TEMP%\offline-restore-%RANDOM%%RANDOM%"
mkdir "%WORK%" || ( set "WORK=" & set RC=1& goto :done )
set "REPO=%WORK%\repo"
set "LIST=%WORK%\list.txt"
set "MSG=%WORK%\message.txt"

rem Never run git inside the repository on the file server itself:
rem git refuses it there with "detected dubious ownership", because
rem the share is owned by another account. Only clone and push are
rem used, which are allowed.
git clone --quiet "%REMOTE%" "%REPO%"
if errorlevel 1 (
    echo [ERROR] Cannot clone this repository.
    echo         If git says "dubious ownership", run the command that
    echo         git shows ^(git config --global --add safe.directory ...^)
    echo         and try again.
    set RC=1
    goto :done
)
git -C "%REPO%" rev-parse --verify --quiet refs/remotes/origin/main >nul
if errorlevel 1 goto :noimport
git -C "%REPO%" checkout --quiet -B main origin/main
if errorlevel 1 (
    echo [ERROR] Cannot check out main of this repository.
    set RC=1
    goto :done
)

rem One line per import, newest first: commit, date, i + contents,
rem v + version. The letters keep the columns when a value is empty.
rem It goes through a file, not "for /f" on the command, so that cmd
rem does not read the format a second time.
git -C "%REPO%" log --grep=Offline-Import: --date=short --format="%%H %%cd i%%(trailers:key=Offline-Import,valueonly,separator=%%x2C) v%%(trailers:key=Offline-Version,valueonly,separator=%%x2C)" >"%LIST%"
if errorlevel 1 (
    echo [ERROR] Cannot read the history of this repository.
    set RC=1
    goto :done
)
echo.
echo Imports of %TOOL%, newest first (* is the version now):
echo.
echo     Date        Contents  Version
set NOW=
for /f "usebackq tokens=1-4" %%A in ("%LIST%") do call :row "%%B" "%%C" "%%D"
if not defined NOW goto :noimport
echo.

rem The version: the argument, or ask. A leading v is allowed.
if defined WANT goto :havewant
set /p "WANT=Version or contents to restore (Enter to stop): "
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
git -C "%REPO%" diff-tree --quiet HEAD %TARGET%
if errorlevel 2 (
    echo [ERROR] Cannot compare with that version. Nothing was changed.
    set RC=1
    goto :done
)
if not errorlevel 1 (
    echo [OK] The files are already the same as that version. Nothing to do.
    goto :done
)

echo Changes to go back to %TOOL% %SHOW%:
echo.
git --no-pager -C "%REPO%" diff --stat HEAD %TARGET%
echo.
echo [NOTE] This changes main of %REMOTE%, which everyone shares.
echo        Each user gets it with the next update.bat.
echo        Every file goes back to that import, and files added later
echo        are removed. The files that may be edited here (such as
echo        config.example.yaml) go back too, without the edits made
echo        after that import.
set ANS=
set /p "ANS=Type Y to restore, or Enter to stop: "
call :isyes || goto :stopped

rem The index becomes exactly the files of that import. Committing it
rem as it is, without "git add", keeps every byte.
git -C "%REPO%" read-tree -u --reset %TARGET%
if errorlevel 1 (
    echo [ERROR] Cannot take the files of that version. Nothing was changed.
    set RC=1
    goto :done
)

rem Copy the marker lines of that import. import.bat then takes this
rem commit as the last import, so the version left now can be imported
rem again, and the files edited here are compared with the right ones.
>"%MSG%" echo Restore %SHOW%
>>"%MSG%" echo.
git -C "%REPO%" log -1 --format="%%(trailers:key=Offline-Import,key=Offline-Version,key=Offline-Upstream)" %TARGET% >>"%MSG%"
if errorlevel 1 (
    echo [ERROR] Cannot write the commit message. Nothing was changed.
    set RC=1
    goto :done
)
git -C "%REPO%" commit --quiet -F "%MSG%"
if errorlevel 1 (
    echo [ERROR] Commit failed. Nothing was changed. If git asks who you are, set
    echo         git config --global user.name  "Your Name"
    echo         git config --global user.email "you@example.com"
    set RC=1
    goto :done
)
git -C "%REPO%" push --quiet origin HEAD:refs/heads/main
if errorlevel 1 (
    echo.
    echo [ERROR] The push was refused. Nothing was changed on the file server.
    echo         Someone may have imported at the same time. Run this
    echo         again and look at the list.
    set RC=1
    goto :done
)
echo.
echo [OK] Restored %TOOL% %SHOW% in %REMOTE%
echo      To go forward again, run this again and choose the newer version,
echo      or import its zip.
goto :done

:stopped
echo Stopped. Nothing was changed.
goto :done

:noimport
echo [ERROR] No import is recorded in %REMOTE%
set RC=1
goto :done

:notfound
echo [ERROR] That version is not in the list. Nothing was changed.
set RC=1

:done
if defined WORK if exist "%WORK%" rmdir /s /q "%WORK%"
popd
if not "%RC%"=="0" echo.& echo [exit code %RC%]

rem Pause only when double-clicked, so the window stays open to read
rem the result. With an argument the caller owns the console.
if "%~1"=="" pause
exit /b %RC%

rem -----------------------------------------------------------
rem  :row "<date>" "i<contents>" "v<version>"  Show one import
rem -----------------------------------------------------------
:row
set "I=%~2"
set "V=%~3"
set "I=%I:~1%"
set "V=%V:~1%"
if not defined I exit /b 0
if not defined V set "V=-"
set "MARK= "
if not defined NOW set "MARK=*"
set NOW=1
echo  %MARK%  %~1  %I%   %V%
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
if /i "%I%"=="%WANT%" set "TARGET=%~1"
if /i "%V%"=="%WANT%" set "TARGET=%~1"
if not defined TARGET exit /b 0
set "SHOW=(%I%)"
if defined V set "SHOW=%V% (%I%)"
exit /b 0

rem  :plain  Errorlevel 1 when CHECK has any character but letters,
rem  digits, ".", "_" and "-". With all of those as delimiters, only
rem  another character leaves a token.
:plain
for /f "eol=. delims=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-" %%X in ("%CHECK%") do exit /b 1
exit /b 0

rem -----------------------------------------------------------
rem  :askroot  Ask for the folder until it exists, or Enter to stop
rem -----------------------------------------------------------
:askroot
echo.
echo Type the folder of the Git repositories on the file server.
echo   e.g. \\fileserver\share\git
echo Press Enter without typing to stop.
set R=
set /p "R=Folder: "
if not defined R exit /b 0
call :cleanroot
if not defined R exit /b 0
if exist "%R%\" exit /b 0
echo [ERROR] Folder not found: %R%
goto :askroot

rem  :cleanroot  Drop quotes and a trailing backslash (from paste)
:cleanroot
set "R=%R:"=%"
if not defined R exit /b 0
if "%R:~-1%"=="\" set "R=%R:~0,-1%"
exit /b 0

rem  :isyes  Errorlevel 0 when ANS is Y or YES
:isyes
if /i "%ANS%"=="y" exit /b 0
if /i "%ANS%"=="yes" exit /b 0
exit /b 1

rem -----------------------------------------------------------
rem  :defline "<before =>" "<after =>"  One line of import_all.txt
rem  (the same as in import_all.bat; ZIPDIR is not used here)
rem -----------------------------------------------------------
:defline
set "K=%~1"
set "V=%~2"
call :trim K
call :trim V
if not defined K exit /b 0
rem A comment after a byte order mark at the top of the file.
if not "%K:#=%"=="%K%" exit /b 0
if /i "%K%"=="ROOT" (
    set "ROOT=%V%"
    exit /b 0
)
if /i "%K%"=="ZIPDIR" exit /b 0
if not "%K: =%"=="%K%" (
    echo [ERROR] Not understood: %K%
    echo         Write ^<tool^> or ^<tool^>=^<folder^>, one per line.
    set BAD=1
    exit /b 0
)
set "TOOLS=%TOOLS% %K%"
set "ROOT_%K%=%V%"
exit /b 0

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
