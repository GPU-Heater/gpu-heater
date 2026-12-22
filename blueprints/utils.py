import os
import base64
import re
import shutil
import subprocess
import tempfile
import time
import requests
import trafilatura
from bs4 import BeautifulSoup
from ddgs import DDGS

from ollama import Client

from blueprints.config import OLLAMA_HOST
from blueprints.database import get_setting, set_setting, get_chat_options
from blueprints.ai_models import analyze_audio_file, get_ffmpeg_exe
from blueprints.model_slot import register_model, use_model


class SlotClient(Client):
    def _slot_stream(self, method, *args, **kwargs):
        with use_model("ollama"):
            stream = method(*args, **kwargs)
            try:
                for part in stream:
                    yield part
            finally:
                close = getattr(stream, "close", None)
                if close:
                    close()

    def chat(self, *args, **kwargs):
        if kwargs.get("stream"):
            return self._slot_stream(super().chat, *args, **kwargs)
        with use_model("ollama"):
            return super().chat(*args, **kwargs)

    def generate(self, *args, **kwargs):
        if kwargs.get("stream"):
            return self._slot_stream(super().generate, *args, **kwargs)
        with use_model("ollama"):
            return super().generate(*args, **kwargs)

    def embed(self, *args, **kwargs):
        with use_model("ollama"):
            return super().embed(*args, **kwargs)
from blueprints.ai_context import build_ai_context, build_ollama_options

def get_ollama_client():
    t_en = get_setting("timeout_enabled") == "true"
    
    if t_en:
        t_sec_str = get_setting("timeout_sec")
        try:
            timeout_val = float(t_sec_str)
        except Exception:
            timeout_val = 300.0
    else:
        timeout_val = None 
        
    return SlotClient(host=OLLAMA_HOST, timeout=timeout_val)

def search_duckduckgo(query, max_results=3):
    try:
        results = []
        ddgs = DDGS()
        for r in ddgs.text(query, max_results=max_results):
            results.append(f"Title: {r.get('title')}\nSummary: {r.get('body')}\nSource: {r.get('href')}")
        return "\n\n".join(results)
    except Exception:
        return ""

def extract_and_save_context(user_message, ai_options=None):
    current_context = get_setting("personal_context")
    sys_msg = "You are an information extraction tool. Extract PERMANENT, PERSONAL facts or preferences about the user from their message. If none exist, type 'NONE'. If they exist, format them as short bullet points."
    try:
        context = build_ai_context(user_message, ai_options)
        if context:
            sys_msg += "\n\n" + context
        client = get_ollama_client()
        response = client.chat(
            model=get_setting("default_model"),
            messages=[{"role": "system", "content": sys_msg}, {"role": "user", "content": user_message}],
            options=build_ollama_options(ai_options, num_predict=512, num_ctx=4096),
        )
        extracted = response['message']['content'].strip()
        if extracted and "NONE" not in extracted.upper() and len(extracted) > 4:
            new_context = current_context + "\n- " + extracted if current_context else "- " + extracted
            set_setting("personal_context", new_context.strip())
    except:
        pass

def clean_chat_title(text, max_length=50):
    text = re.sub(r"<think>.*?(</think>|$)", "", text or "", flags=re.DOTALL | re.IGNORECASE)
    text = text.split("</think>")[-1]
    text = re.sub(r"^\s*(```|~~~).*$", "", text, flags=re.MULTILINE)
    lines = [line.strip() for line in text.splitlines() if re.search(r"\w", line)]
    if len(lines) > 1:
        lines = [line for line in lines if not line.rstrip("*_ ").endswith(":")] or lines
    if not lines:
        return None

    title = re.sub(r"<[^>]+>", "", lines[0])
    title = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", title)
    title = re.sub(r"^(?:(?:#{1,6}|[-+*>•])\s+)+", "", title)
    title = re.sub(r"[*`]+|~~", "", title)
    title = re.sub(r"(?<!\w)_+|_+(?!\w)", "", title).strip()
    title = re.sub(r"^(chat title|conversation title|title|başlık)\s*:\s*", "", title, flags=re.IGNORECASE)
    title = re.sub(r"\s+", " ", title).strip(" \"'“”‘’«»")
    title = re.sub(r"[.!?]+$", "", title).strip(" \"'“”‘’«»")
    if len(title) > max_length:
        shortened = title[:max_length + 1].rsplit(" ", 1)[0]
        title = shortened if len(shortened) <= max_length else title[:max_length]
    return title.strip() or None


def generate_chat_title(summary_context, ai_options=None, ai_context=None):
    prompt = (
        "Create a concise, meaningful title for this conversation in prompt and answer's language. Consider BOTH the user's request "
        "and the assistant's response so the title reflects the actual topic and outcome, not merely a copy "
        "of the user's first prompt.\n\n"
        f"Conversation:\n{summary_context}"
    )
    title_rules = (
        "\n\nWrite the title now. Use 3-6 words on a single line of plain text. Do not use Markdown, "
        "asterisks, hashes, backticks, lists, links, emojis or quotes. Return ONLY the title, without explanation."
    )
    try:
        context = build_ai_context(summary_context, ai_options) if ai_context is None else ai_context
        if context:
            prompt += "\n\n" + context
        client = get_ollama_client()
        res = client.chat(
            model=get_setting("default_model"),
            messages=[{"role": "user", "content": prompt + title_rules}],
            options=build_ollama_options(ai_options, num_predict=-1, num_ctx=4096, temperature=0.25),
        )
        return clean_chat_title(res['message']['content'])
    except Exception as e:
        print(f"Title Generation Error: {e}")
        return None

def encode_image_to_base64(image_path):
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode('utf-8')

VIDEO_MAX_FRAMES = 16
VIDEO_FRAME_WIDTH = 768


def _probe_duration(media_path):
    result = subprocess.run(
        [get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-i", media_path],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr.decode("utf-8", errors="ignore"))
    if not match:
        return 0.0
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _has_audio_stream(media_path):
    result = subprocess.run(
        [get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-i", media_path],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    return bool(re.search(r"Stream #.*Audio:", result.stderr.decode("utf-8", errors="ignore")))


def process_video(video_path, max_frames=VIDEO_MAX_FRAMES):
    duration = _probe_duration(video_path)
    audio_path = None
    if _has_audio_stream(video_path):
        candidate = video_path + ".wav"
        result = subprocess.run(
            [get_ffmpeg_exe(), "-nostdin", "-v", "error", "-y", "-i", video_path, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", candidate],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )
        if result.returncode == 0 and os.path.exists(candidate) and os.path.getsize(candidate) > 44:
            audio_path = candidate

    frame_dir = tempfile.mkdtemp(prefix="video_frames_", dir=os.path.dirname(video_path))
    timestamps = []
    if duration > 0:
        step = duration / max_frames
        timestamps = [min(duration - 0.05, step * i + step / 2) for i in range(max_frames)]
    else:
        timestamps = [0.0]

    frames = []
    for index, timestamp in enumerate(timestamps):
        frame_path = os.path.join(frame_dir, f"frame_{index:03d}.jpg")
        result = subprocess.run(
            [get_ffmpeg_exe(), "-nostdin", "-v", "error", "-y", "-ss", f"{max(timestamp, 0):.3f}", "-i", video_path,
             "-frames:v", "1", "-vf", f"scale='min({VIDEO_FRAME_WIDTH},iw)':-2", "-q:v", "3", frame_path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )
        if result.returncode == 0 and os.path.exists(frame_path) and os.path.getsize(frame_path) > 0:
            frames.append((round(max(timestamp, 0), 2), frame_path))

    return {"audio_path": audio_path, "frames": frames, "frame_dir": frame_dir, "duration": duration}


def describe_video_with_ollama(video_data, user_prompt="", ai_options=None):
    frames = video_data.get("frames") or []
    if not frames:
        return ""
    timeline = ", ".join(f"frame {i + 1} = {timestamp:.1f}s" for i, (timestamp, _) in enumerate(frames))
    system_prompt = (
        "You are a video understanding engine. The attached images are the consecutive frames of ONE video, "
        "in chronological order. Treat them as a continuous video, not as separate photos. Describe the scenes, "
        "people, objects, actions, motion, camera movement, on-screen text and how events change over time. "
        "Reference timestamps when useful. Be factual and do not invent audio."
    )
    user_text = (
        f"Video duration: {video_data.get('duration', 0):.1f}s. Frame timestamps: {timeline}.\n"
        f"User request for context: {user_prompt or 'Describe the video.'}\n"
        "Return a detailed chronological visual description of the video."
    )
    client = get_ollama_client()
    response = client.chat(
        model=get_setting("default_model"),
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text, "images": [encode_image_to_base64(path) for _, path in frames]},
        ],
        options=build_ollama_options(ai_options, num_predict=2048, num_ctx=32768, temperature=0.2),
    )
    return response['message']['content'].strip()


def merge_video_analysis(filename, visual_description, speech, sounds, duration=0.0):
    parts = [f"--- Video: {filename} ({duration:.1f}s) ---"]
    parts.append("[Visual Analysis (Ollama vision model)]\n" + (visual_description or "No visual description available."))
    parts.append("[Speech Transcript (Qwen2-Audio)]\n" + (speech or "No speech detected."))
    parts.append("[Detected Sounds (Qwen2-Audio)]\n" + (sounds or "No distinct sounds detected."))
    return "\n\n" + "\n\n".join(parts)


def analyze_audio(audio_path):
    transcribed_text, audio_types = "", ""
    if audio_path and os.path.exists(audio_path):
        try:
            transcribed_text, audio_types = analyze_audio_file(audio_path)
        except Exception as e:
            print(f"[Audio Analysis Warning]: {e}")
            audio_types = "Audio could not be analyzed."
    return transcribed_text, audio_types


def cleanup_files(file_list):
    for filepath in file_list:
        if filepath and os.path.exists(filepath):
            try:
                if os.path.isdir(filepath):
                    shutil.rmtree(filepath, ignore_errors=True)
                else:
                    os.remove(filepath)
            except Exception:
                pass
            
def clean_markdown_for_tts(text):
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)
    text = re.sub(r'<!--archive-media-->.*?<!--/archive-media-->', '', text, flags=re.DOTALL)
    text = re.sub(r'```.*?```', '', text, flags=re.DOTALL)
    text = re.sub(r'!\[.*?\]\(.*?\)', '', text)
    text = re.sub(r'http[s]?://\S+', '', text)
    text = re.sub(r'[*_`#]+', '', text)
    if text and text[-1] not in ['.', '!', '?', '…']:
        text += "."
    return text.strip()

def summarize_chunks_generator(text, user_prompt):
    chunk_size = 12000
    chunks = [text[i:i+chunk_size] for i in range(0, len(text), chunk_size)]
    client = get_ollama_client()
    combined_summary = ""
    saved_options = get_chat_options()
    ai_context = build_ai_context(user_prompt, saved_options)
    ai_options = build_ollama_options(saved_options, num_predict=1000, num_ctx=8192)
    
    for i, chunk in enumerate(chunks):
        yield {"status": f"🔍 Reading Part {i+1}/{len(chunks)}..."}
        sys_msg = "You are a data extraction assistant. Read this part of a large document and extract key information relevant to the user's prompt. Be concise and skip conversational filler."
        
        try:
            response = client.chat(model=get_setting("default_model"), messages=[
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": f"User's Goal: {user_prompt}\n\n{ai_context}\n\nDocument Part {i+1}:\n{chunk}"}
            ], stream=True, options=ai_options)
            
            chunk_res = ""
            for r in response:
                chunk_res += r['message']['content']
                yield {"ping": True}
                
            combined_summary += f"\n\n--- AI Summary of Part {i+1} ---\n{chunk_res.strip()}"
        except Exception as e:
            combined_summary += f"\n\n[Part {i+1} analysis failed: {e}]"
            
    yield {"done": combined_summary}

def extract_urls(text):
    url_pattern = r'https?://[^\s<>"]+|www\.[^\s<>"]+'
    return re.findall(url_pattern, text)

def scrape_webpage_content(url, max_chars=12000):
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,tr;q=0.8"
        }
        
        response = requests.get(url, headers=headers, timeout=10)
        
        if response.status_code != 200:
            return f"[The webpage could not be accessed. HTTP Error Code: {response.status_code}]"

        extracted_text = trafilatura.extract(response.text, include_comments=False, include_tables=True)

        if not extracted_text or len(extracted_text.strip()) < 100:
            soup = BeautifulSoup(response.text, 'html.parser')
            for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form"]):
                tag.decompose()
            extracted_text = soup.get_text(separator=' ', strip=True)

        if not extracted_text:
            return "[No readable text content found on the webpage.]"

        return extracted_text[:max_chars].strip()

    except Exception as e:
        return f"[Web scraping error: {str(e)}]"

def unload_ollama_models(wait=False, timeout=20):
    try:
        res = requests.get(f"{OLLAMA_HOST}/api/ps", timeout=5)
        if res.status_code != 200:
            return
        models = res.json().get("models", [])
        if not models:
            return
        for m in models:
            requests.post(
                f"{OLLAMA_HOST}/api/generate",
                json={"model": m["name"], "keep_alive": 0},
                timeout=30,
            )
        if not wait:
            return
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(0.5)
            check = requests.get(f"{OLLAMA_HOST}/api/ps", timeout=5)
            if check.status_code == 200 and not check.json().get("models"):
                time.sleep(1)
                return
    except requests.exceptions.ConnectionError:
        return
    except Exception as e:
        print(f"Model Unload Error: {e}")


register_model("ollama", lambda: unload_ollama_models(wait=True))
