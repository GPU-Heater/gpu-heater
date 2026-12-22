import os
import sys
import json
import base64
import re
import shutil
import subprocess
import tempfile
import time
import numpy as np
import requests
import trafilatura
from bs4 import BeautifulSoup
from ddgs import DDGS
from PIL import Image, ImageDraw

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


RENDER_3D_VERTEX_SHADER = """
#version 330
uniform mat4 view;
uniform mat4 projection;
in vec3 in_position;
in vec3 in_color;
in vec2 in_uv;
out vec3 v_position;
out vec3 v_color;
out vec2 v_uv;
void main() {
    vec4 position = view * vec4(in_position, 1.0);
    v_position = position.xyz;
    v_color = in_color;
    v_uv = in_uv;
    gl_Position = projection * position;
}
"""

RENDER_3D_FRAGMENT_SHADER = """
#version 330
uniform sampler2D surface;
in vec3 v_position;
in vec3 v_color;
in vec2 v_uv;
out vec4 fragment;
void main() {
    vec3 normal = normalize(cross(dFdx(v_position), dFdy(v_position)));
    float light = 0.35 + 0.65 * max(dot(normal, normalize(vec3(0.3, 0.5, 1.0))), 0.0);
    fragment = vec4(v_color * texture(surface, v_uv).rgb * light, 1.0);
}
"""


def _create_offscreen_context():
    import moderngl

    if sys.platform.startswith("linux"):
        try:
            return moderngl.create_context(standalone=True, backend="egl")
        except Exception:
            pass
    return moderngl.create_context(standalone=True)


def _mesh_surface(mesh):
    corners = len(mesh.faces) * 3
    uv = np.zeros((corners, 2))
    image = None
    visual = mesh.visual
    if visual.kind == "texture":
        material = visual.material
        image = getattr(material, "baseColorTexture", None) or getattr(material, "image", None)
        if image is not None and visual.uv is not None:
            uv = np.asarray(visual.uv)[mesh.faces].reshape(-1, 2)
            factor = getattr(material, "baseColorFactor", None)
            color = np.array([255, 255, 255]) if factor is None else np.asarray(factor)[:3]
        else:
            image = None
            color = np.asarray(material.main_color)[:3]
        colors = np.tile(color, (corners, 1))
    elif visual.kind == "vertex":
        colors = np.asarray(visual.vertex_colors)[mesh.faces].reshape(-1, 4)[:, :3]
    else:
        colors = np.repeat(np.asarray(visual.face_colors)[:, :3], 3, axis=0)
    return colors / 255.0, uv, image or Image.new("RGB", (1, 1), (255, 255, 255))


def _camera_look_at(eye, target, up=(0.0, 1.0, 0.0)):
    eye = np.asarray(eye, dtype=np.float64)
    target = np.asarray(target, dtype=np.float64)
    up = np.asarray(up, dtype=np.float64)

    z = eye - target
    z /= np.linalg.norm(z)
    x = np.cross(up, z)
    if np.linalg.norm(x) < 1e-6:
        x = np.cross(np.array([0.0, 0.0, 1.0]), z)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)

    mat = np.eye(4)
    mat[:3, 0] = x
    mat[:3, 1] = y
    mat[:3, 2] = z
    mat[:3, 3] = eye
    return mat


def render_contact_sheet(mesh, output_path, cell_size=512):
    import moderngl

    center = mesh.bounds.mean(axis=0)
    radius = float(np.linalg.norm(mesh.extents)) * 0.5
    if not np.isfinite(radius) or radius <= 0:
        raise ValueError("Model has no visible size.")

    positions = (np.asarray(mesh.triangles).reshape(-1, 3) - center) / radius
    colors, uv, image = _mesh_surface(mesh)
    vertices = np.hstack([positions, colors, uv]).astype("f4")

    dist, near, far = 2.7, 0.1, 10.0
    focal = 1.0 / np.tan(np.radians(45.0) / 2.0)
    projection = np.array([
        [focal, 0.0, 0.0, 0.0],
        [0.0, focal, 0.0, 0.0],
        [0.0, 0.0, (far + near) / (near - far), 2.0 * far * near / (near - far)],
        [0.0, 0.0, -1.0, 0.0],
    ])

    views = [
        ("Front", (0.0, 0.0, dist), (0.0, 1.0, 0.0)),
        ("Back", (0.0, 0.0, -dist), (0.0, 1.0, 0.0)),
        ("Right", (dist, 0.0, 0.0), (0.0, 1.0, 0.0)),
        ("Left", (-dist, 0.0, 0.0), (0.0, 1.0, 0.0)),
        ("Top", (0.0, dist, 0.0), (0.0, 0.0, -1.0)),
        ("Bottom", (0.0, -dist, 0.0), (0.0, 0.0, 1.0)),
    ]

    canvas = Image.new("RGB", (cell_size * 3, cell_size * 2), (24, 24, 28))
    draw = ImageDraw.Draw(canvas)
    size = (cell_size, cell_size)

    ctx = _create_offscreen_context()
    try:
        ctx.gc_mode = "context_gc"
        ctx.enable_only(moderngl.DEPTH_TEST)
        program = ctx.program(vertex_shader=RENDER_3D_VERTEX_SHADER, fragment_shader=RENDER_3D_FRAGMENT_SHADER)
        program["projection"].write(projection.T.astype("f4").tobytes())
        vao = ctx.vertex_array(program, [(ctx.buffer(vertices.tobytes()), "3f 3f 2f", "in_position", "in_color", "in_uv")])

        image = image.convert("RGB").transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        image.thumbnail((4096, 4096))
        texture = ctx.texture(image.size, 3, image.tobytes(), alignment=1)
        texture.build_mipmaps()
        texture.use()

        samples = min(4, ctx.max_samples)
        target = ctx.framebuffer(ctx.renderbuffer(size, 4, samples=samples), ctx.depth_renderbuffer(size, samples=samples))
        resolved = ctx.simple_framebuffer(size)

        for index, (label, eye, up) in enumerate(views):
            px, py = (index % 3) * cell_size, (index // 3) * cell_size
            view = np.linalg.inv(_camera_look_at(eye, (0.0, 0.0, 0.0), up))
            program["view"].write(view.T.astype("f4").tobytes())
            target.use()
            target.clear(1.0, 1.0, 1.0, 1.0)
            vao.render()
            ctx.copy_framebuffer(resolved, target)
            img = Image.frombytes("RGB", size, resolved.read(components=3, alignment=1))
            canvas.paste(img.transpose(Image.Transpose.FLIP_TOP_BOTTOM), (px, py))
            draw.rectangle([px + 8, py + 8, px + 115, py + 32], fill=(0, 0, 0))
            draw.text((px + 16, py + 14), label, fill=(240, 240, 240))
    finally:
        ctx.gc()
        ctx.release()

    canvas.save(output_path, format="PNG")
    return output_path


def analyze_and_render(file_path, output_image_path):
    import trimesh

    mesh = trimesh.load(file_path, force="mesh")
    if mesh.is_empty or not len(mesh.faces):
        return {"error": "Model is empty or not readable."}

    solid = mesh.copy()
    solid.merge_vertices(merge_tex=True, merge_norm=True)

    bounds = mesh.bounds
    dims = mesh.extents
    is_watertight = bool(solid.is_watertight)

    report = {
        "file": os.path.basename(file_path),
        "faces": int(len(mesh.faces)),
        "vertices": int(len(mesh.vertices)),
        "dimensions_xyz": {
            "width_x": round(float(dims[0]), 3),
            "height_y": round(float(dims[1]), 3),
            "depth_z": round(float(dims[2]), 3),
        },
        "border_box_min": [round(float(v), 3) for v in bounds[0]],
        "border_box_max": [round(float(v), 3) for v in bounds[1]],
        "surface": round(float(mesh.area), 3),
        "centroid": [round(float(v), 3) for v in mesh.centroid],
        "watertight": is_watertight,
        "winding_consistent": bool(solid.is_winding_consistent),
        "euler_count": int(solid.euler_number),
        "body_count": int(solid.body_count),
        "volume": round(float(solid.volume), 3) if is_watertight else None,
        "render": None,
    }

    if not is_watertight:
        report["warning"] = "Model is not watertight."
    try:
        render_contact_sheet(mesh, output_image_path)
        report["render"] = output_image_path
    except Exception as e:
        report["render_warning"] = f"Render photo not generated: {e}"

    return report


def analyze_3d_model(file_path, filename, output_image_path):
    try:
        report = analyze_and_render(file_path, output_image_path)
    except Exception as e:
        print(f"[3D Analysis Warning]: {e}")
        report = {"error": f"3D model could not be analyzed: {e}"}

    render_path = report.pop("render", None)
    report["file"] = filename
    text = f"\n\n--- 3D Model: {filename} ---\n[Geometry Analysis] (lengths are in the file's own units)\n"
    text += json.dumps(report, indent=2, ensure_ascii=False)
    if render_path:
        text += "\n[Render] An attached image shows this model in six labeled views: Front, Back, Right, Left, Top, Bottom."
    return text, render_path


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
