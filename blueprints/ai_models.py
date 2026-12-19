import gc
import os
import re
import subprocess
import threading
import warnings

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(BASE_DIR, "models_cache")

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HOME"] = os.path.join(CACHE_DIR, "huggingface")
os.environ["TRANSFORMERS_CACHE"] = os.path.join(CACHE_DIR, "huggingface")
os.environ["TORCH_HOME"] = os.path.join(CACHE_DIR, "torch")
os.environ["XDG_CACHE_HOME"] = CACHE_DIR
os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"

warnings.filterwarnings("ignore", category=FutureWarning)

import numpy as np
import torch
import torchaudio

from blueprints.model_slot import register_model, use_model

try:
    import perth
    if not hasattr(perth, "PerthImplicitWatermarker") or perth.PerthImplicitWatermarker is None:
        class DummyWatermarker:
            def __init__(self, *args, **kwargs): pass
            def apply_watermark(self, wav, *args, **kwargs): return wav
        perth.PerthImplicitWatermarker = DummyWatermarker
except Exception:
    pass

AUDIO_MODEL_INT4_REPO = "Sergei6000/Qwen2-Audio-7B-Instruct-Int4"
AUDIO_MODEL_FP16_REPO = "Qwen/Qwen2-Audio-7B-Instruct"
AUDIO_MODEL_DIR = os.path.join(CACHE_DIR, "qwen2-audio-7b-instruct")
AUDIO_MODEL_INT4_DIR = os.path.join(CACHE_DIR, "qwen2-audio-7b-instruct-int4")
AUDIO_SAMPLE_RATE = 16000
AUDIO_CHUNK_SECONDS = 30
AUDIO_MAX_SECONDS = 3600

EMBEDDING_MODEL_REPO = "BAAI/bge-m3"
EMBEDDING_MODEL_DIR = os.path.join(CACHE_DIR, "bge-m3")
EMBEDDING_MODEL_NAME = "bge-m3"

_audio_model = None
_audio_processor = None
_audio_lock = threading.RLock()
_embedding_model = None
_embedding_lock = threading.RLock()
_tts_engine = None


def get_ffmpeg_exe():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def _has_model_files(path):
    return os.path.isfile(os.path.join(path, "config.json"))


def _audio_device():
    if torch.cuda.is_available() and getattr(torch.version, "hip", None) is None:
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def _free_cuda_memory():
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def _offload_memory_map():
    free_bytes, _total = torch.cuda.mem_get_info(0)
    gpu_budget = max(int(free_bytes / (1024 ** 2)) - 1024, 512)
    return {0: f"{gpu_budget}MiB", "cpu": "64GiB"}


def _load_cuda_audio_model(model_class, source):
    try:
        return model_class.from_pretrained(
            source,
            device_map={"": 0},
            dtype=torch.float16,
            low_cpu_mem_usage=True,
        )
    except Exception as gpu_error:
        _free_cuda_memory()
        print(f"-> Qwen2-Audio does not fit fully in GPU memory, using GPU + CPU offload: {gpu_error}")
    return model_class.from_pretrained(
        source,
        device_map="auto",
        max_memory=_offload_memory_map(),
        dtype=torch.float16,
        low_cpu_mem_usage=True,
    )


def get_audio_model():
    global _audio_model, _audio_processor
    with _audio_lock:
        if _audio_model is not None:
            return _audio_model, _audio_processor
        try:
            from transformers import AutoProcessor, Qwen2AudioForConditionalGeneration

            device = _audio_device()
            if device == "cuda" and _has_model_files(AUDIO_MODEL_INT4_DIR):
                source = AUDIO_MODEL_INT4_DIR
                mode_label = "INT4 (Pre-quantized)"
            elif device == "mps" and _has_model_files(AUDIO_MODEL_DIR):
                source = AUDIO_MODEL_DIR
                mode_label = "MPS (FP16)"
            elif _has_model_files(AUDIO_MODEL_DIR):
                source = AUDIO_MODEL_DIR
                mode_label = device.upper()
            else:
                raise FileNotFoundError(f"Qwen2-Audio model files were not found in {CACHE_DIR}")

            print(f"-> Loading Audio Model: Qwen2-Audio-7B-Instruct ({mode_label})")
            processor = AutoProcessor.from_pretrained(source)
            if device == "cuda":
                _free_cuda_memory()
                model = _load_cuda_audio_model(Qwen2AudioForConditionalGeneration, source)
            else:
                dtype = torch.float16 if device == "mps" else torch.bfloat16
                model = Qwen2AudioForConditionalGeneration.from_pretrained(
                    source,
                    dtype=dtype,
                    low_cpu_mem_usage=True,
                )
                model = model.to(device)
            model.eval()
            _audio_model, _audio_processor = model, processor
        except Exception as e:
            print(f"[Audio Model Load Warning]: {e}")
            _audio_model, _audio_processor = None, None
            _free_cuda_memory()
        return _audio_model, _audio_processor


def unload_audio_model():
    global _audio_model, _audio_processor
    with _audio_lock:
        if _audio_model is None:
            return
        _audio_model = None
        _audio_processor = None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            try:
                torch.mps.empty_cache()
            except Exception:
                pass


def get_embedding_model():
    global _embedding_model
    with _embedding_lock:
        if _embedding_model is None:
            if not _has_model_files(EMBEDDING_MODEL_DIR):
                raise FileNotFoundError(f"bge-m3 model files were not found in {EMBEDDING_MODEL_DIR}")
            from sentence_transformers import SentenceTransformer
            print("-> Loading Embedding Model: bge-m3")
            _embedding_model = SentenceTransformer(EMBEDDING_MODEL_DIR, device=_audio_device())
            _embedding_model.max_seq_length = 8192
        return _embedding_model


def embed_texts(texts):
    if not texts:
        return []
    with use_model("embedding"):
        model = get_embedding_model()
        vectors = model.encode(
            list(texts),
            batch_size=8,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
    return vectors.tolist()


def load_audio_samples(audio_path, max_seconds=AUDIO_MAX_SECONDS):
    command = [
        get_ffmpeg_exe(), "-nostdin", "-v", "error", "-i", audio_path,
        "-t", str(max_seconds), "-vn", "-ac", "1", "-ar", str(AUDIO_SAMPLE_RATE),
        "-f", "f32le", "-",
    ]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode != 0 and not result.stdout:
        raise RuntimeError(result.stderr.decode("utf-8", errors="ignore").strip() or "Audio decode failed.")
    return np.frombuffer(result.stdout, dtype=np.float32).copy()


AUDIO_ANALYSIS_PROMPT = (
    "Listen to the entire audio carefully and answer in exactly this format:\n"
    "SPEECH: <verbatim transcription of every spoken or sung word in its original language, or NONE>\n"
    "SOUNDS: <precise description of all non-speech audio such as music, genre, instruments, singing, animals, "
    "vehicles, machines, nature, ambience, noises and effects, plus speaker gender, emotion and tone; or NONE>"
)


def _parse_audio_answer(answer):
    speech_match = re.search(r"SPEECH\s*:\s*(.*?)(?=\n\s*SOUNDS\s*:|$)", answer, flags=re.IGNORECASE | re.DOTALL)
    sounds_match = re.search(r"SOUNDS\s*:\s*(.*)$", answer, flags=re.IGNORECASE | re.DOTALL)
    speech = speech_match.group(1).strip() if speech_match else answer.strip()
    sounds = sounds_match.group(1).strip() if sounds_match else ""
    if speech.upper().strip(" .") == "NONE":
        speech = ""
    if sounds.upper().strip(" .") == "NONE":
        sounds = ""
    return speech, sounds


def _format_timestamp(seconds):
    seconds = int(seconds)
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def analyze_audio_file(audio_path):
    with use_model("audio"), _audio_lock:
        model, processor = get_audio_model()
        if model is None or processor is None:
            raise RuntimeError("Qwen2-Audio model is not available.")

        samples = load_audio_samples(audio_path)
        if samples.size == 0:
            return "", ""

        chunk_size = AUDIO_CHUNK_SECONDS * AUDIO_SAMPLE_RATE
        chunks = [samples[i:i + chunk_size] for i in range(0, samples.size, chunk_size)]
        chunks = [chunk for chunk in chunks if chunk.size >= AUDIO_SAMPLE_RATE // 2]
        multi_chunk = len(chunks) > 1

        conversation = [
            {"role": "system", "content": "You are a precise audio understanding assistant."},
            {"role": "user", "content": [
                {"type": "audio", "audio_url": "audio_input"},
                {"type": "text", "text": AUDIO_ANALYSIS_PROMPT},
            ]},
        ]
        text = processor.apply_chat_template(conversation, add_generation_prompt=True, tokenize=False)

        speech_parts, sound_parts = [], []
        for index, chunk in enumerate(chunks):
            inputs = processor(text=text, audio=[chunk], sampling_rate=AUDIO_SAMPLE_RATE, return_tensors="pt")
            inputs = inputs.to("cuda:0" if _audio_device() == "cuda" else model.device)
            if "input_features" in inputs:
                inputs["input_features"] = inputs["input_features"].to(model.dtype)
            with torch.inference_mode():
                generated = model.generate(**inputs, max_new_tokens=768, do_sample=False)
            generated = generated[:, inputs["input_ids"].shape[1]:]
            answer = processor.batch_decode(generated, skip_special_tokens=True, clean_up_tokenization_spaces=False)[0]
            speech, sounds = _parse_audio_answer(answer)
            prefix = ""
            if multi_chunk:
                start = index * AUDIO_CHUNK_SECONDS
                prefix = f"[{_format_timestamp(start)}-{_format_timestamp(start + chunk.size / AUDIO_SAMPLE_RATE)}] "
            if speech:
                speech_parts.append(prefix + speech)
            if sounds:
                sound_parts.append(prefix + sounds)

        return "\n".join(speech_parts).strip(), "\n".join(sound_parts).strip()


def get_tts_engine():
    global _tts_engine
    if _tts_engine is None:
        try:
            from chatterbox.mtl_tts import ChatterboxMultilingualTTS
            tts_device = "cuda" if _audio_device() == "cuda" else "cpu"
            _tts_engine = ChatterboxMultilingualTTS.from_pretrained(device=tts_device)
        except Exception as e:
            print(f"[TTS Engine Load Warning]: {e}")
            _tts_engine = None
    return _tts_engine


tts_engine = True


def get_sanitized_reference_voice(voice_path, max_duration_sec=7.5):
    try:
        waveform, sample_rate = torchaudio.load(voice_path)
        max_samples = int(max_duration_sec * sample_rate)
        if waveform.shape[-1] > max_samples:
            waveform = waveform[:, :max_samples]
            temp_path = voice_path + "_sanitized.wav"
            torchaudio.save(temp_path, waveform, sample_rate)
            return temp_path
    except Exception:
        pass
    return voice_path


def trim_trailing_artifacts(wav_tensor, sample_rate=24000, threshold_db=-35):
    if not isinstance(wav_tensor, torch.Tensor):
        wav_tensor = torch.tensor(wav_tensor)
    amplitude = torch.abs(wav_tensor)
    max_amp = torch.max(amplitude)
    if max_amp == 0:
        return wav_tensor
    threshold = max_amp * (10 ** (threshold_db / 20))
    non_silent_indices = torch.where(amplitude > threshold)[-1]
    if len(non_silent_indices) > 0:
        last_index = non_silent_indices[-1].item()
        cutoff = min(wav_tensor.shape[-1], last_index + int(sample_rate * 0.1))
        return wav_tensor[..., :cutoff]
    return wav_tensor


def generate_tts_audio(text, lang, voice_path, output_path):
    with use_model("tts"):
        _generate_tts_audio(text, lang, voice_path, output_path)


def unload_embedding_model():
    global _embedding_model
    with _embedding_lock:
        if _embedding_model is None:
            return
        _embedding_model = None
    _free_cuda_memory()


def unload_tts_engine():
    global _tts_engine
    if _tts_engine is None:
        return
    _tts_engine = None
    _free_cuda_memory()


def _generate_tts_audio(text, lang, voice_path, output_path):
    engine = get_tts_engine()
    if not engine:
        raise Exception("Chatterbox model is not available or not installed.")

    clean_voice_path = get_sanitized_reference_voice(voice_path)
    try:
        wav = engine.generate(
            text=text,
            language_id=lang,
            audio_prompt_path=clean_voice_path
        )
    finally:
        if clean_voice_path != voice_path and os.path.exists(clean_voice_path):
            try:
                os.remove(clean_voice_path)
            except Exception:
                pass

    if not isinstance(wav, torch.Tensor):
        wav = torch.tensor(wav)
    if wav.dim() == 1:
        wav = wav.unsqueeze(0)

    sr = getattr(engine, 'sr', 24000)
    cleaned_wav = trim_trailing_artifacts(wav, sample_rate=sr)
    torchaudio.save(output_path, cleaned_wav.cpu(), sr)


register_model("audio", unload_audio_model)
register_model("embedding", unload_embedding_model)
register_model("tts", unload_tts_engine)