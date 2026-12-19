import os
import platform
import sys
import warnings

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(BASE_DIR, "models_cache")

os.environ["HF_HOME"] = os.path.join(CACHE_DIR, "huggingface")
os.environ["TORCH_HOME"] = os.path.join(CACHE_DIR, "torch")
os.environ["XDG_CACHE_HOME"] = CACHE_DIR
os.environ["HF_HUB_OFFLINE"] = "0"
os.environ["TRANSFORMERS_OFFLINE"] = "0"
os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"
warnings.filterwarnings("ignore")

AUDIO_MODEL_INT4_REPO = "Sergei6000/Qwen2-Audio-7B-Instruct-Int4"
AUDIO_MODEL_FP16_REPO = "Qwen/Qwen2-Audio-7B-Instruct"

AUDIO_MODEL_INT4_DIR = os.path.join(CACHE_DIR, "qwen2-audio-7b-instruct-int4")
AUDIO_MODEL_FP16_DIR = os.path.join(CACHE_DIR, "qwen2-audio-7b-instruct")

EMBEDDING_MODEL_REPO = "BAAI/bge-m3"
EMBEDDING_MODEL_DIR = os.path.join(CACHE_DIR, "bge-m3")


def has_model_files(path):
    return os.path.isfile(os.path.join(path, "config.json"))


def detect_target_platform():
    import torch

    if torch.cuda.is_available() and getattr(torch.version, "hip", None) is None:
        return "cuda"

    if platform.system() == "Darwin" and torch.backends.mps.is_available():
        return "mps"

    return "unsupported"


def download_embedding_model():
    from huggingface_hub import snapshot_download
    if has_model_files(EMBEDDING_MODEL_DIR):
        print("-> bge-m3 already present.")
        return
    print("-> Downloading bge-m3 into models_cache...")
    snapshot_download(
        repo_id=EMBEDDING_MODEL_REPO,
        local_dir=EMBEDDING_MODEL_DIR,
        ignore_patterns=["onnx/*", "imgs/*", "*.onnx", "*.onnx_data", "colbert_linear.pt", "sparse_linear.pt"],
    )


def download_audio_model():
    from huggingface_hub import snapshot_download

    target = detect_target_platform()

    if target == "cuda":
        if has_model_files(AUDIO_MODEL_INT4_DIR):
            print("-> Qwen2-Audio INT4 (NVIDIA) already present.")
            return
        print(f"-> Downloading pre-quantized INT4 model ({AUDIO_MODEL_INT4_REPO})...")
        snapshot_download(repo_id=AUDIO_MODEL_INT4_REPO, local_dir=AUDIO_MODEL_INT4_DIR)
        print("-> Qwen2-Audio INT4 ready.")

    elif target == "mps":
        if has_model_files(AUDIO_MODEL_FP16_DIR):
            print("-> Qwen2-Audio (Apple Silicon) already present.")
            return
        print(f"-> Downloading Apple Silicon compatible model ({AUDIO_MODEL_FP16_REPO})...")
        snapshot_download(repo_id=AUDIO_MODEL_FP16_REPO, local_dir=AUDIO_MODEL_FP16_DIR)
        print("-> Qwen2-Audio (Apple Silicon) ready.")

    else:
        print("-> Skipping Qwen2-Audio: Supported hardware (NVIDIA CUDA or Apple Silicon) not detected.")


def download_tts_model():
    import torch
    if os.getenv("INSTALL_CHATTERBOX") != "1":
        print("-> Skipping Chatterbox TTS download.")
        return
    try:
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS
        device = "cuda" if detect_target_platform() == "cuda" else "cpu"
        ChatterboxMultilingualTTS.from_pretrained(device=device)
    except Exception as exc:
        print(f"-> Chatterbox TTS note: {exc}")


def init_database():
    sys.path.insert(0, BASE_DIR)
    from blueprints.database import init_db
    init_db()
    print("-> Database ready.")


def main():
    target = detect_target_platform()
    print(f"-> Detected Target Hardware: {target}")
    targets = set(sys.argv[1:]) or {"embedding", "audio", "tts", "db"}
    if "embedding" in targets:
        download_embedding_model()
    if "audio" in targets:
        download_audio_model()
    if "tts" in targets:
        download_tts_model()
    if "db" in targets:
        init_database()


if __name__ == "__main__":
    main()