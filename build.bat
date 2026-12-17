@echo off
setlocal
cd /d "%~dp0"
echo ============================================================
echo   Building Self-Contained DiscordMirror.exe & Installer (v1.17)
echo ============================================================

echo [1/6] Cleaning up any previous build artifacts...
taskkill /F /IM DiscordMirror.exe >nul 2>&1
if exist "DiscordMirror.exe" del /F /Q "DiscordMirror.exe"
if exist "DiscordMirrorSetup.exe" del /F /Q "DiscordMirrorSetup.exe"
if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"
if exist "Output" rmdir /s /q "Output"
if exist "build_deps" rmdir /s /q "build_deps"

echo [2/6] Installing build dependencies & VC++ Runtime via winget...
winget install -e --id Microsoft.VCRedist.2015+.x64 --accept-package-agreements --accept-source-agreements
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
winget install -e --id UB-Mannheim.TesseractOCR --accept-package-agreements --accept-source-agreements
winget install -e --id JRSoftware.InnoSetup --accept-package-agreements --accept-source-agreements
winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements

echo [3/6] Installing Python packages (PyInstaller, pystray, mss, pillow, pytesseract, rapidfuzz)...
py -3.12 -m pip install --upgrade pyinstaller pystray mss pillow pytesseract rapidfuzz || goto :fail

echo [4/6] Staging bundled Tesseract OCR runtime...
mkdir "build_deps\tesseract"
if exist "%ProgramFiles%\Tesseract-OCR\tesseract.exe" (
    xcopy /E /I /Y "%ProgramFiles%\Tesseract-OCR\*" "build_deps\tesseract\" >nul
) else if exist "%LocalAppData%\Programs\Tesseract-OCR\tesseract.exe" (
    xcopy /E /I /Y "%LocalAppData%\Programs\Tesseract-OCR\*" "build_deps\tesseract\" >nul
) else (
    echo ERROR: Could not locate Tesseract-OCR installation folder.
    goto :fail
)

echo [5/6] Compiling self-contained single-file DiscordMirror.exe (with built-in Tesseract OCR)...
set "PYI_WORK=%TEMP%\DiscordMirror_pyi_work"
if exist "%PYI_WORK%" rmdir /s /q "%PYI_WORK%"
py -3.12 -m PyInstaller --noconfirm --clean --onefile --noconsole ^
    --workpath "%PYI_WORK%" --specpath "%PYI_WORK%" --distpath "%~dp0dist" ^
    --paths "%~dp0." ^
    --add-data "%~dp0build_deps\tesseract;tesseract" ^
    --collect-all pystray --hidden-import PIL._tkinter_finder ^
    --name DiscordMirror "%~dp0discord_mirror.pyw" || goto :fail

copy /Y "dist\DiscordMirror.exe" "DiscordMirror.exe" >nul || goto :fail
if exist "build" rmdir /s /q "build"
if exist "%PYI_WORK%" rmdir /s /q "%PYI_WORK%"

echo [6/6] Packaging DiscordMirrorSetup.exe right in the main folder...
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
"%ISCC%" installer.iss || goto :fail

if exist "build_deps" rmdir /s /q "build_deps"
if exist "dist" rmdir /s /q "dist"

echo.
echo ============================================================
echo   SUCCESS! Ready in this folder:
echo     1. DiscordMirrorSetup.exe  (Auto-removes old build on install)
echo     2. DiscordMirror.exe       (Standalone Single-File App)
echo ============================================================
start "" explorer.exe /select,"%~dp0DiscordMirrorSetup.exe"
pause
exit /b 0

:fail
echo.
echo Build failed. See the error message above.
pause
exit /b 1
