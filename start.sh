#!/usr/bin/env bash
set -e

RED='\033[0;91m'
GREEN='\033[0;92m'
YELLOW='\033[0;93m'
CYAN='\033[0;96m'
RESET='\033[0m'

cd "$(dirname "$0")"

export PROJECT_DIR="$(pwd)"
export HF_HOME="$PROJECT_DIR/models_cache/huggingface"
export TRANSFORMERS_CACHE="$PROJECT_DIR/models_cache/huggingface"
export TORCH_HOME="$PROJECT_DIR/models_cache/torch"
export XDG_CACHE_HOME="$PROJECT_DIR/models_cache"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1

mkdir -p "$HF_HOME" "$TORCH_HOME"

if [ -d "./venv" ]; then
    if ! ./venv/bin/python -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,11) else 1)" >/dev/null 2>&1 || [ ! -f "./venv/.gpu_heater_ready" ]; then
        echo -e "${YELLOW}Existing venv is not a complete Python 3.11 environment. Removing venv...${RESET}"
        rm -rf ./venv
    fi
fi

if [ ! -f "./venv/bin/python" ]; then
    echo -e "${CYAN}=========================================${RESET}"
    echo -e "${CYAN}           GPU-Heater Setup              ${RESET}"
    echo -e "${CYAN}=========================================${RESET}"

    install_package() {
        if command -v brew &> /dev/null; then
            brew install "$@"
        elif command -v apt-get &> /dev/null; then
            sudo apt-get update && sudo apt-get install -y "$@"
        elif command -v dnf &> /dev/null; then
            sudo dnf install -y "$@"
        elif command -v pacman &> /dev/null; then
            sudo pacman -Sy --noconfirm "$@"
        fi
    }

    find_python() {
        for candidate in \
            "$(brew --prefix python@3.11 2>/dev/null)/bin/python3.11" \
            python3.11 python3 python
        do
            if [ -x "$candidate" ] || command -v "$candidate" &> /dev/null; then
                local ver
                ver=$("$candidate" -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>/dev/null || true)
                if [[ "$ver" == "3.11" ]]; then
                    echo "$candidate"
                    return 0
                fi
            fi
        done
        return 1
    }

    PYTHON_CMD=$(find_python || true)

    if [ -z "$PYTHON_CMD" ]; then
        echo -e "\n${YELLOW}[Prerequisite] Python 3.11 was not detected.${RESET}"
        read -r -p "Install Python 3.11 now? (Y/N): " install_py_choice
        if [[ "$install_py_choice" =~ ^[Yy]$ ]]; then
            if command -v brew &> /dev/null; then
                brew install python@3.11
            elif command -v apt-get &> /dev/null; then
                sudo apt-get update && sudo apt-get install -y python3.11 python3.11-venv python3-pip
            else
                install_package python3.11 python3.11-venv python3-pip
            fi
            PYTHON_CMD=$(find_python || true)
            if [ -z "$PYTHON_CMD" ]; then
                echo -e "${RED}Failed to locate compatible Python after installation.${RESET}"
                exit 1
            fi
        else
            echo -e "${RED}Please install Python 3.11 manually.${RESET}"
            exit 1
        fi
    fi

    if ! command -v git &> /dev/null; then
        echo -e "\n${YELLOW}[Prerequisite] Git is missing.${RESET}"
        read -r -p "Install Git now? (Y/N): " install_git_choice
        if [[ "$install_git_choice" =~ ^[Yy]$ ]]; then
            install_package git
        fi
    fi

    if ! command -v ffmpeg &> /dev/null; then
        echo -e "\n${YELLOW}[Prerequisite] FFmpeg is missing.${RESET}"
        read -r -p "Install FFmpeg now? (Y/N): " install_ff_choice
        if [[ "$install_ff_choice" =~ ^[Yy]$ ]]; then
            install_package ffmpeg
        fi
    fi

    if ! command -v ollama &> /dev/null; then
        echo -e "\n${YELLOW}[Prerequisite] Ollama is missing.${RESET}"
        read -r -p "Install Ollama now? (Y/N): " install_ollama_choice
        if [[ "$install_ollama_choice" =~ ^[Yy]$ ]]; then
            curl -fsSL https://ollama.com/install.sh | sh
        fi
    fi

    OS_TYPE="$(uname -s)"
    ARCH_TYPE="$(uname -m)"

    echo -e "\n${YELLOW}Please select the PyTorch hardware target:${RESET}"
    if [ "$OS_TYPE" == "Darwin" ] && [ "$ARCH_TYPE" == "arm64" ]; then
        echo -e "${YELLOW}1) Apple Silicon (MPS - Recommended for M1/M2/M3/M4)${RESET}"
        echo -e "${YELLOW}2) CPU${RESET}"
    else
        echo -e "${YELLOW}1) NVIDIA GPU (CUDA 12.4 - Recommended)${RESET}"
        echo -e "${YELLOW}2) CPU${RESET}"
    fi
    read -r -p "Enter choice (1 or 2): " target_choice

    echo -e "\n${YELLOW}[Optional] Chatterbox TTS (Text-to-Speech) Model (~1-2 GB)${RESET}"
    echo -e "${YELLOW}Note: This model is used for generating spoken audio responses.${RESET}"
    echo -e "${YELLOW}If you skip this, text chat and voice recognition (STT) will work fine,${RESET}"
    echo -e "${YELLOW}but you will not be able to listen to voice responses.${RESET}"
    read -r -p "Do you want to download Chatterbox TTS model? (Y/N, Default: N): " install_tts_choice
    if [[ "$install_tts_choice" =~ ^[Yy]$ ]]; then
        ENABLE_CHATTERBOX=1
    else
        ENABLE_CHATTERBOX=0
    fi
    
    echo -e "\n${CYAN}Models: Qwen2-Audio-7B-Instruct (INT4) for audio, bge-m3 for embeddings (stored in models_cache).${RESET}"

    echo -e "\n${GREEN}[1/4] Creating virtual environment...${RESET}"
    "$PYTHON_CMD" -m venv venv

    PIP_PATH="./venv/bin/pip"
    PYTHON_PATH="./venv/bin/python"

    "$PYTHON_PATH" -m pip install --upgrade pip

    echo -e "\n${GREEN}[2/4] Installing requirements...${RESET}"
    "$PIP_PATH" install -r requirements.txt

    echo -e "\n${GREEN}[3/4] Installing PyTorch...${RESET}"
    if [ "$target_choice" == "1" ]; then
        if [ "$OS_TYPE" == "Darwin" ] && [ "$ARCH_TYPE" == "arm64" ]; then
            "$PIP_PATH" install torch==2.6.0 torchaudio==2.6.0 torchvision==0.21.0
        else
            "$PIP_PATH" install torch==2.6.0+cu124 torchaudio==2.6.0+cu124 torchvision==0.21.0+cu124 --extra-index-url https://download.pytorch.org/whl/cu124
            "$PIP_PATH" install bitsandbytes==0.51.0
        fi
    else
        "$PIP_PATH" install torch==2.6.0 torchaudio==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cpu
    fi

    echo -e "\n${GREEN}[4/4] Pre-caching models and initializing database...${RESET}"
    HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 INSTALL_CHATTERBOX="$ENABLE_CHATTERBOX" "$PYTHON_PATH" setup_models.py || echo -e "${RED}Model download failed. Missing models will be retried at the next start.${RESET}"

    "$PYTHON_PATH" -c "import flask, transformers, chromadb, huggingface_hub, sentence_transformers, accelerate, torch"
    echo ok > ./venv/.gpu_heater_ready

    echo -e "\n${GREEN}Setup completed successfully!${RESET}\n"
fi

echo -e "${CYAN}Starting GPU-Heater...${RESET}"

if ! ./venv/bin/python -c "import flask, transformers, chromadb, huggingface_hub, sentence_transformers, accelerate, trimesh, moderngl" >/dev/null 2>&1; then
    echo -e "${YELLOW}Installing missing Python packages...${RESET}"
    ./venv/bin/pip install -r requirements.txt
fi
if ./venv/bin/python -c "import sys, torch; sys.exit(0 if torch.cuda.is_available() else 1)" >/dev/null 2>&1; then
    ./venv/bin/python -c "import bitsandbytes" >/dev/null 2>&1 || ./venv/bin/pip install bitsandbytes==0.51.0
fi

if [ ! -f "./models_cache/bge-m3/config.json" ] || { [ ! -f "./models_cache/qwen2-audio-7b-instruct/config.json" ] && [ ! -f "./models_cache/qwen2-audio-7b-instruct-int4/config.json" ]; }; then
    echo -e "${YELLOW}Downloading missing local models into models_cache...${RESET}"
    HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 ./venv/bin/python setup_models.py embedding audio || true
fi

if ! pgrep -x "ollama" >/dev/null; then
    if command -v ollama >/dev/null 2>&1; then
        echo -e "${CYAN}Starting Ollama service...${RESET}"
        ollama serve >/dev/null 2>&1 &
        sleep 2
    fi
fi

mkdir -p user/logs
LOGFILE="user/logs/gpu_heater_$(date +'%Y%m%d_%H%M%S').log"

echo -e "${CYAN}Logs are being written to $LOGFILE${RESET}"
./venv/bin/python -u app.py 2>&1 | tee "$LOGFILE"