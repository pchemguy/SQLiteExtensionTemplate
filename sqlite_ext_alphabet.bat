@echo off

:: https://github.com/pchemguy/SQLiteExtensionTemplate

:: ============================================================================ MAIN BEGIN
:: ============================================================================
:MAIN

set "EXIT_STATUS=0"

call :COLOR_SCHEME

echo:
echo --------------------------------------------------------------------------------
echo %WARN% Preparing SQLite Alphabet Demo.
echo:

if "%SQLITE_ENABLE_ALPHABET%"=="0" (
    echo %INFO% Alphabet Demo extension is disabled via SQLITE_ENABLE_ALPHABET=0, skipping.
    exit /b 0
)

rem A template checkout uses one complete local component, including both headers.
if exist "%~dp0src\" (
    set "ALPHABET_SRC=%~dp0src"
) else (
    set "ALPHABET_SRC=%CACHEDIR%\SQLiteExtensionTemplate\src"
    call :ALPHABET_DOWNLOAD || exit /b !ERRORLEVEL!
)

call :EXTRA_SRC_THIRD   || exit /b !ERRORLEVEL!

echo:
echo %WARN% Completed SQLite Alphabet Demo preparation.
echo --------------------------------------------------------------------------------
echo:

if not defined EXIT_STATUS (set "EXIT_STATUS=0")
exit /b %EXIT_STATUS%
:: ============================================================================
:: ============================================================================ MAIN END


:: ############################################################################
:: ############################################################################
:: ############################################################################


:: ============================================================================ ALPHABET_DOWNLOAD BEGIN
:: ============================================================================
:ALPHABET_DOWNLOAD

setlocal
set "SECTION=ALPHABET_DOWNLOAD"

call :MKDIR__DIR "%CACHEDIR%\SQLiteExtensionTemplate\src" || exit /b !ERRORLEVEL!

set "NAME=Alphabet"
set "DIR_PREFIX=%CACHEDIR%\SQLiteExtensionTemplate\src"
set "URL_PREFIX=https://raw.githubusercontent.com/pchemguy/SQLiteExtensionTemplate/refs/heads/main/src"
set MODULES=^
    "alphabet.c" ^
    "alphabet.h" ^
    "alphabet_api.h"

for %%M in (%MODULES%) do (
    call "%~dp0download_file.bat" "%NAME%" "%DIR_PREFIX%\%%~M" "%URL_PREFIX%/%%~M" || exit /b !ERRORLEVEL!
)

echo:
echo %INFO% ~~~~~ %SECTION% ~~~~~
echo:
endlocal & exit /b 0
:: ============================================================================
:: ============================================================================ ALPHABET_DOWNLOAD END


:: ============================================================================ EXTRA_SRC_THIRD BEGIN
:: ============================================================================
:EXTRA_SRC_THIRD

set "SECTION=EXTRA_SRC_THIRD"

call "%TOOLDIR%\stage_sources.bat" "%~nx0" ^
    ALPHABET "%ALPHABET_SRC%\alphabet.c" ^
    --header "%ALPHABET_SRC%\alphabet.h" ^
    --header "%ALPHABET_SRC%\alphabet_api.h"
if not "%ERRORLEVEL%"=="0" exit /b %ERRORLEVEL%

if "%USE_TEST%"=="1" (
    set OPT_XTRA=%OPT_XTRA% ^
                 -DALPHABET_TEST ^
                 -DALPHABET_BUILD_LIB
)

echo:
echo %INFO% ~~~~~ %SECTION% ~~~~~
echo:
exit /b 0
:: ============================================================================
:: ============================================================================ EXTRA_SRC_THIRD END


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
