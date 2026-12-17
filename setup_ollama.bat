@echo off
setlocal
title Discord Mirror — Installing Ollama & Upgraded Local AI Squad + 3B Critic
echo ============================================================
echo   Discord Mirror Setup: Ollama + Upgraded Local AI Squad
echo ============================================================
echo.

echo [1/6] Configuring Ollama to keep all models loaded in RAM at once...
setx OLLAMA_MAX_LOADED_MODELS 5 >nul 2>&1
setx OLLAMA_NUM_PARALLEL 5 >nul 2>&1
setx OLLAMA_KEEP_ALIVE -1 >nul 2>&1
set "OLLAMA_MAX_LOADED_MODELS=5"
set "OLLAMA_NUM_PARALLEL=5"
set "OLLAMA_KEEP_ALIVE=-1"

echo [2/6] Checking for Ollama...
where ollama >nul 2>&1
if %errorlevel% neq 0 (
    if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" (
        set "PATH=%LOCALAPPDATA%\Programs\Ollama;%PATH%"
    ) else (
        echo       Ollama not found. Installing via winget...
        winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements
        if %errorlevel% neq 0 (
            echo       Winget unavailable. Downloading official OllamaSetup.exe...
            powershell -NoProfile -Command "Invoke-WebRequest -Uri 'https://ollama.com/download/OllamaSetup.exe' -OutFile '%TEMP%\OllamaSetup.exe'"
            "%TEMP%\OllamaSetup.exe" /SILENT
        )
        set "PATH=%LOCALAPPDATA%\Programs\Ollama;%PATH%"
    )
)

echo       Restarting Ollama service with multi-model concurrency...
taskkill /F /IM ollama.exe >nul 2>&1
taskkill /F /IM "ollama app.exe" >nul 2>&1
timeout /t 2 /nobreak >nul
start "" /B ollama serve
timeout /t 4 /nobreak >nul

echo.
echo [3/6] Pulling Vex — Qwen2.5-1.5B (qwen2.5:1.5b, ~986 MB)...
ollama pull qwen2.5:1.5b

echo.
echo [4/6] Pulling Nova — Llama3.2-1B (llama3.2:1b, ~1.3 GB)...
ollama pull llama3.2:1b

echo.
echo [5/6] Pulling Atlas — Gemma3-1B (gemma3:1b, ~815 MB)...
ollama pull gemma3:1b

echo.
echo [6/6] Pulling Sage [Primary 3B Critic] — Qwen2.5-3B (qwen2.5:3b, ~1.9 GB)...
ollama pull qwen2.5:3b

echo.
echo ============================================================
echo   All models installed & configured to run simultaneously!
echo ============================================================
exit /b 0
