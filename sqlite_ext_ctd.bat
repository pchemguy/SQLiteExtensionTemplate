@echo off

:: https://github.com/pchemguy/SQLiteExtensionTemplate

:: ============================================================================ MAIN BEGIN
:: ============================================================================
:MAIN

set "EXIT_STATUS=0"

call :COLOR_SCHEME

echo:
echo --------------------------------------------------------------------------------
echo %WARN% Preparing SQLite CTD.
echo:

:: CTD exposes a standalone C API inside the amalgamation. It has no
:: SQLite initializer or feature guard and runs whenever hooks are enabled.

rem A template checkout uses one complete local component, including both headers.
if exist "%~dp0src\" (
    set "CTD_SRC=%~dp0src"
) else (
    set "CTD_SRC=%CACHEDIR%\SQLiteExtensionTemplate\src"
    call :CTD_DOWNLOAD || exit /b !ERRORLEVEL!
)

call "%TOOLDIR%\stage_sources.bat" "%~nx0" ^
    --plain "%CTD_SRC%\ctd.c" ^
    --header "%CTD_SRC%\ctd.h" ^
    --header "%CTD_SRC%\ctd_api.h"
if not "%ERRORLEVEL%"=="0" exit /b %ERRORLEVEL%

if "%USE_TEST%"=="1" set "OPT_XTRA=%OPT_XTRA% -DCTD_TEST -DCTD_BUILD_LIB"

echo:
echo %WARN% Completed SQLite CTD preparation.
echo --------------------------------------------------------------------------------
echo:

if not defined EXIT_STATUS (set "EXIT_STATUS=0")
exit /b %EXIT_STATUS%
:: ============================================================================
:: ============================================================================ MAIN END


:: ############################################################################
:: ############################################################################
:: ############################################################################


:: ============================================================================ CTD_DOWNLOAD BEGIN
:: ============================================================================
:CTD_DOWNLOAD

setlocal
set "SECTION=CTD_DOWNLOAD"

call :MKDIR__DIR "%CACHEDIR%\SQLiteExtensionTemplate\src" || exit /b !ERRORLEVEL!

set "NAME=CTD"
set "DIR_PREFIX=%CACHEDIR%\SQLiteExtensionTemplate\src"
set "URL_PREFIX=https://raw.githubusercontent.com/pchemguy/SQLiteExtensionTemplate/refs/heads/main/src"
set MODULES=^
    "ctd.c" ^
    "ctd.h" ^
    "ctd_api.h"

for %%M in (%MODULES%) do (
    call "%~dp0download_file.bat" "%NAME%" "%DIR_PREFIX%\%%~M" "%URL_PREFIX%/%%~M" || exit /b !ERRORLEVEL!
)

echo:
echo %INFO% ~~~~~ %SECTION% ~~~~~
echo:
endlocal & exit /b 0
:: ============================================================================
:: ============================================================================ CTD_DOWNLOAD END


:: ============================================================================ MKDIR__DIR BEGIN
:: ============================================================================
:MKDIR__DIR

:: Creates the target directory if the path does not exist.
::
:: %~1 - Full target directory path.
::
:: Accepts an existing path without checking its type.
:: Fails if mkdir fails or the path is still missing.

setlocal
set "SECTION=MKDIR__DIR"
set "EXIT_STATUS=0"

if "%~1"=="" (
    set "EXIT_STATUS=1"
    echo %ERROR% Missing required target directory.
    echo %INFO%  USAGE: call :MKDIR__DIR "{FULL TARGET DIRECTORY PATH}"
    goto :MKDIR__DIR_EXIT
)

set "TARGETDIR=%~1"

if exist "%TARGETDIR%" (
    echo %INFO% "%TARGETDIR%" already exists.
    goto :MKDIR__DIR_EXIT
)

cmd /c mkdir "%TARGETDIR%" || set "EXIT_STATUS=1"
if not exist "%TARGETDIR%"   (set "EXIT_STATUS=1")

if not "%EXIT_STATUS%"=="0" (
    echo %ERROR% Failed to create "%TARGETDIR%"
) else (
    echo %INFO% Created "%TARGETDIR%".
)

:MKDIR__DIR_EXIT

echo:
echo %INFO% ~~~~~ %SECTION% ~~~~~
echo:
if not defined EXIT_STATUS (set "EXIT_STATUS=0")
endlocal & exit /b %EXIT_STATUS%
:: ============================================================================
:: ============================================================================ MKDIR__DIR END


:: ============================================================================ COLOR_SCHEME BEGIN
:: ============================================================================
:COLOR_SCHEME
:: ---------------------------------------------------------------------
:: Color Scheme (with NOCOLOR fallback)
:: ---------------------------------------------------------------------

if defined _ARG_NOCOLOR set "NOCOLOR=1"
if defined NO_COLOR set "NOCOLOR=1"
if defined NOCOLOR (
    set  "INFO= [INFO]  "
    set  "OKOK= [-OK-]  "
    set  "WARN= [WARN]  "
    set "ERROR= [ERROR] "
) else (
    set  "INFO=[100;92m [INFO]  [0m"
    set  "OKOK=[103;94m [-OK-]  [0m"
    set  "WARN=[106;35m [WARN]  [0m"
    set "ERROR=[105;34m [ERROR] [0m"
)

exit /b 0
:: ============================================================================
:: ============================================================================ COLOR_SCHEME END
