@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"

set "PROJECT_DIR=%~dp0"
set "HF_HOME=%PROJECT_DIR%models_cache\huggingface"
set "TRANSFORMERS_CACHE=%PROJECT_DIR%models_cache\huggingface"
set "TORCH_HOME=%PROJECT_DIR%models_cache\torch"
set "XDG_CACHE_HOME=%PROJECT_DIR%models_cache"

set "HF_HUB_OFFLINE=1"
set "TRANSFORMERS_OFFLINE=1"

if not exist "models_cache\huggingface" mkdir "models_cache\huggingface"
if not exist "models_cache\torch" mkdir "models_cache\torch"

for /f %%a in ('echo prompt $E ^| cmd') do set "ESC=%%a"
set "RED=%ESC%[91m"
set "GREEN=%ESC%[92m"
set "YELLOW=%ESC%[93m"
set "CYAN=%ESC%[96m"
set "RESET=%ESC%[0m"

set "VENV_OK=0"
if exist ".\venv\Scripts\python.exe" (
    .\venv\Scripts\python.exe -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,11) else 1)" >NUL 2>&1
    if not errorlevel 1 if exist ".\venv\.gpu_heater_ready" set "VENV_OK=1"
)
if "!VENV_OK!"=="1" goto :RunApp
if exist ".\venv" (
    echo %YELLOW%Existing venv is not a complete Python 3.11 environment. Removing venv...%RESET%
    rd /s /q "venv"
)

echo %CYAN%=========================================%RESET%
echo %CYAN%           GPU-Heater Setup              %RESET%
echo %CYAN%=========================================%RESET%

call :FindPython311
if not defined PYTHON_EXE (
    echo.
    echo %YELLOW%[Prerequisite] Python 3.11 was not detected. Installing Python 3.11...%RESET%
    where winget >NUL 2>&1
    if not errorlevel 1 (
        winget install -e --id Python.Python.3.11 --scope user --accept-package-agreements --accept-source-agreements
    ) else (
        curl -L -o "%TEMP%\python-3.11.9-amd64.exe" https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe
        start /wait "" "%TEMP%\python-3.11.9-amd64.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1
        del "%TEMP%\python-3.11.9-amd64.exe"
    )
    call :FindPython311
)
if not defined PYTHON_EXE (
    echo %RED%Python 3.11 could not be found. Install it with: winget install -e --id Python.Python.3.11%RESET%
    pause
    exit /b 1
)
echo %GREEN%-^> Using Python 3.11: !PYTHON_EXE!%RESET%

echo.
echo %YELLOW%[Prerequisite] Checking Git...%RESET%
where git >NUL 2>&1
if errorlevel 1 (
    echo %RED%-^> Git is missing.%RESET%
    set /p "INSTALL_GIT=Download and install Git? (Y/N): "
    if /i "!INSTALL_GIT!"=="Y" (
        echo %GREEN%Downloading Git...%RESET%
        curl -L -o "%TEMP%\GitSetup.exe" https://github.com/git-for-windows/git/releases/download/v2.45.0.windows.1/Git-2.45.0-64-bit.exe
        start /wait "" "%TEMP%\GitSetup.exe" /VERYSILENT /NORESTART
        del "%TEMP%\GitSetup.exe"
    )
) else (
    echo %GREEN%-^> Git is installed.%RESET%
)

echo.
echo %YELLOW%[Prerequisite] Checking Ollama...%RESET%
where ollama >NUL 2>&1
if errorlevel 1 (
    echo %RED%-^> Ollama is missing.%RESET%
    set /p "INSTALL_OLLAMA=Download and install Ollama? (Y/N): "
    if /i "!INSTALL_OLLAMA!"=="Y" (
        echo %GREEN%Downloading Ollama...%RESET%
        curl -L -o "%TEMP%\OllamaSetup.exe" https://ollama.com/download/OllamaSetup.exe
        start /wait "" "%TEMP%\OllamaSetup.exe"
        del "%TEMP%\OllamaSetup.exe"
    )
) else (
    echo %GREEN%-^> Ollama is installed.%RESET%
)

echo.
echo %YELLOW%Please select the PyTorch hardware target:%RESET%
echo %YELLOW%1) NVIDIA GPU (CUDA 12.4 - Recommended)%RESET%
echo %YELLOW%2) CPU%RESET%
set /p "TARGET_CHOICE=Enter choice (1 or 2): "

echo.
echo %YELLOW%[Optional] Chatterbox TTS (Text-to-Speech) Model (~1-2 GB)%RESET%
echo %YELLOW%Note: This model is used for generating spoken audio responses.%RESET%
echo %YELLOW%If you skip this, text chat and voice recognition (STT) will work fine,%RESET%
echo %YELLOW%but you will not be able to listen to voice responses.%RESET%
set /p "INSTALL_TTS=Do you want to download Chatterbox TTS model? (Y/N, Default: N): "
set "ENABLE_CHATTERBOX=0"
if /i "!INSTALL_TTS!"=="Y" set "ENABLE_CHATTERBOX=1"

echo.
echo %CYAN%Models: Qwen2-Audio-7B-Instruct (INT4) for audio, bge-m3 for embeddings (stored in models_cache).%RESET%

echo.
echo %GREEN%[1/4] Creating virtual environment...%RESET%
"!PYTHON_EXE!" -m venv venv
if errorlevel 1 (
    echo %RED%Virtual environment could not be created.%RESET%
    pause
    exit /b 1
)

set "PIP_PATH=.\venv\Scripts\pip.exe"
set "PYTHON_PATH=.\venv\Scripts\python.exe"

!PYTHON_PATH! -m pip install --upgrade pip

echo.
echo %GREEN%[2/4] Installing requirements...%RESET%
!PIP_PATH! install -r requirements.txt
if errorlevel 1 (
    echo %RED%Requirements installation failed. Fix the error above and run start.bat again.%RESET%
    pause
    exit /b 1
)

echo.
echo %GREEN%[3/4] Installing PyTorch...%RESET%
if "!TARGET_CHOICE!"=="1" (
    !PIP_PATH! install torch==2.6.0+cu124 torchaudio==2.6.0+cu124 torchvision==0.21.0+cu124 --extra-index-url https://download.pytorch.org/whl/cu124
    !PIP_PATH! install bitsandbytes==0.51.0
) else (
    !PIP_PATH! install torch==2.6.0 torchaudio==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cpu
)
if errorlevel 1 (
    echo %RED%PyTorch installation failed. Run start.bat again.%RESET%
    pause
    exit /b 1
)
!PYTHON_PATH! -c "import flask, transformers, chromadb, huggingface_hub, sentence_transformers, accelerate, torch" >NUL 2>&1
if errorlevel 1 (
    echo %RED%Python packages are incomplete. Run start.bat again.%RESET%
    pause
    exit /b 1
)
echo ok> "venv\.gpu_heater_ready"

echo.
echo %GREEN%[4/4] Pre-caching models and initializing database...%RESET%
set "HF_HUB_OFFLINE="
set "TRANSFORMERS_OFFLINE="
set "INSTALL_CHATTERBOX=!ENABLE_CHATTERBOX!"
!PYTHON_PATH! setup_models.py
if errorlevel 1 echo %RED%Model download failed. Missing models will be retried at the next start.%RESET%
set "HF_HUB_OFFLINE=1"
set "TRANSFORMERS_OFFLINE=1"

echo.
echo %GREEN%Setup completed successfully.%RESET%
echo.

:RunApp
echo %CYAN%Starting GPU-Heater...%RESET%

.\venv\Scripts\python.exe -c "import flask, transformers, chromadb, huggingface_hub, sentence_transformers, accelerate, trimesh, moderngl" >NUL 2>&1
if errorlevel 1 (
    echo %YELLOW%Installing missing Python packages...%RESET%
    .\venv\Scripts\pip.exe install -r requirements.txt
    if errorlevel 1 (
        echo %RED%Requirements installation failed.%RESET%
        pause
        exit /b 1
    )
)
.\venv\Scripts\python.exe -c "import sys, torch; sys.exit(0 if torch.cuda.is_available() else 1)" >NUL 2>&1
if not errorlevel 1 (
    .\venv\Scripts\python.exe -c "import bitsandbytes" >NUL 2>&1
    if errorlevel 1 .\venv\Scripts\pip.exe install bitsandbytes==0.51.0
)

set "NEED_MODELS=0"
if not exist "models_cache\bge-m3\config.json" set "NEED_MODELS=1"
if not exist "models_cache\qwen2-audio-7b-instruct\config.json" if not exist "models_cache\qwen2-audio-7b-instruct-int4\config.json" set "NEED_MODELS=1"
if "!NEED_MODELS!"=="1" (
    echo %YELLOW%Downloading missing local models into models_cache...%RESET%
    set "HF_HUB_OFFLINE="
    set "TRANSFORMERS_OFFLINE="
    .\venv\Scripts\python.exe setup_models.py embedding audio
    set "HF_HUB_OFFLINE=1"
    set "TRANSFORMERS_OFFLINE=1"
)

tasklist /fi "imagename eq ollama.exe" 2>NUL | find /i "ollama.exe" >NUL
if errorlevel 1 (
    where ollama >NUL 2>&1
    if not errorlevel 1 (
        echo %CYAN%Starting Ollama service...%RESET%
        start /b "" ollama serve >NUL 2>&1
        timeout /t 3 /nobreak >NUL
    )
)

if not exist "user\logs" mkdir "user\logs"
for /f "usebackq tokens=*" %%I in (`powershell -NoProfile -Command "Get-Date -Format 'yyyyMMdd_HHmmss'"`) do set "DT=%%I"
set "LOGFILE=user\logs\gpu_heater_%DT%.log"

echo %CYAN%Logs are being written to %LOGFILE%%RESET%
powershell -NoProfile -Command "$PSNativeCommandUseErrorActionPreference = $false; .\venv\Scripts\python.exe -u app.py 2>&1 | ForEach-Object { $_.ToString() } | Tee-Object -FilePath '%LOGFILE%'"
pause
exit /b

:FindPython311
set "PYTHON_EXE="
for /f "delims=" %%P in ('py -3.11 -c "import sys; print(sys.executable)" 2^>NUL') do set "PYTHON_EXE=%%P"
if defined PYTHON_EXE goto :eof
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
    set "PYTHON_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    goto :eof
)
if exist "%ProgramFiles%\Python311\python.exe" (
    set "PYTHON_EXE=%ProgramFiles%\Python311\python.exe"
    goto :eof
)
for %%C in (python3.11 python) do (
    where %%C >NUL 2>&1
    if not errorlevel 1 (
        for /f "delims=" %%P in ('%%C -c "import sys; print(sys.executable if sys.version_info[:2]==(3,11) else '')" 2^>NUL') do (
            if not "%%P"=="" (
                set "PYTHON_EXE=%%P"
                goto :eof
            )
        )
    )
)
goto :eof
