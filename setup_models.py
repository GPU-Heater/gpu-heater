import os
import shutil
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

AUDIO_MODEL_REPO = "Qwen/Qwen2-Audio-7B-Instruct"
AUDIO_MODEL_DIR = os.path.join(CACHE_DIR, "qwen2-audio-7b-instruct")
AUDIO_MODEL_INT4_DIR = os.path.join(CACHE_DIR, "qwen2-audio-7b-instruct-int4")
EMBEDDING_MODEL_REPO = "BAAI/bge-m3"
EMBEDDING_MODEL_DIR = os.path.join(CACHE_DIR, "bge-m3")


def has_model_files(path):
    return os.path.isfile(os.path.join(path, "config.json"))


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
    import torch
    from huggingface_hub import snapshot_download

    if torch.cuda.is_available() and has_model_files(AUDIO_MODEL_INT4_DIR):
        print("-> Qwen2-Audio INT4 already present.")
        return
    if not has_model_files(AUDIO_MODEL_DIR):
        print("-> Downloading Qwen2-Audio-7B-Instruct into models_cache...")
        snapshot_download(repo_id=AUDIO_MODEL_REPO, local_dir=AUDIO_MODEL_DIR)

    if not torch.cuda.is_available():
        print("-> CUDA not found: Qwen2-Audio will run without INT4 quantization on this device.")
        return

    try:
        from transformers import AutoProcessor, BitsAndBytesConfig, Qwen2AudioForConditionalGeneration
        print("-> Quantizing Qwen2-Audio to INT4 (NF4)...")
        quantization_config = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.float16,
        )
        model = Qwen2AudioForConditionalGeneration.from_pretrained(
            AUDIO_MODEL_DIR,
            quantization_config=quantization_config,
            device_map="auto",
            dtype=torch.float16,
            low_cpu_mem_usage=True,
        )
        processor = AutoProcessor.from_pretrained(AUDIO_MODEL_DIR)
        os.makedirs(AUDIO_MODEL_INT4_DIR, exist_ok=True)
        model.save_pretrained(AUDIO_MODEL_INT4_DIR, safe_serialization=True)
        processor.save_pretrained(AUDIO_MODEL_INT4_DIR)
        del model
        torch.cuda.empty_cache()
        shutil.rmtree(AUDIO_MODEL_DIR, ignore_errors=True)
        print("-> Qwen2-Audio INT4 ready.")
    except Exception as exc:
        shutil.rmtree(AUDIO_MODEL_INT4_DIR, ignore_errors=True)
        print(f"-> INT4 export skipped, runtime 4-bit loading will be used: {exc}")


def download_tts_model():
    import torch
    if os.getenv("INSTALL_CHATTERBOX") != "1":
        print("-> Skipping Chatterbox TTS download.")
        return
    try:
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS
        device = "cuda" if torch.cuda.is_available() else "cpu"
        ChatterboxMultilingualTTS.from_pretrained(device=device)
    except Exception as exc:
        print(f"-> Chatterbox TTS note: {exc}")


def init_database():
    sys.path.insert(0, BASE_DIR)
    from blueprints.database import init_db
    init_db()
    print("-> Database ready.")


def main():
    import torch
    print("-> PyTorch Target Device:", "cuda" if torch.cuda.is_available() else "cpu")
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
