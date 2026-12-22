import os
import json
import posixpath
import random
import shutil
import time
import urllib.request
import urllib.parse
import uuid
from werkzeug.utils import secure_filename

from blueprints.config import BASE_DIR, COMFYUI_URL, get_generated_media_folder
from blueprints.prompt_manager import enhance_generation_prompt
from blueprints.model_slot import register_model, use_model

def load_workflow(action):
    base_dir = "workflows"
    
    if action == "to audio":
        workflow_file = f"{base_dir}/to_audio.json"
    elif action == "to 3d model":
        workflow_file = f"{base_dir}/to_3d_model.json"
        
    elif action in ["to image", "to ref image"]:
        workflow_file = f"{base_dir}/to_image_txt2img.json"
    elif action == "to i2i":
        workflow_file = f"{base_dir}/to_image_img2img.json"
        
    elif action in ["to video", "to ref video"]:
        workflow_file = f"{base_dir}/to_video_txt2vid.json"
    elif action == "to i2v":
        workflow_file = f"{base_dir}/to_video_img2vid.json"
    elif action == "to outpaint":
        workflow_file = f"{base_dir}/outpaint.json"
    else:
        raise ValueError(f"Unknown action: {action}")

    if not os.path.exists(workflow_file):
        raise FileNotFoundError(f"Workflow file is missing: {workflow_file}")
        
    with open(workflow_file, "r", encoding="utf-8") as f:
        return json.load(f)
    
COMFYUI_OUTPUT_DIR = os.environ.get("COMFYUI_OUTPUT_DIR", os.path.join(BASE_DIR, "ComfyUI", "output"))
MODEL_3D_EXTS = {".glb", ".gltf", ".obj", ".fbx", ".stl", ".ply", ".usdz", ".splat", ".spz", ".ksplat"}
VIEWABLE_3D_EXTS = {".glb", ".gltf"}
VIDEO_OUTPUT_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".avi"}
AUDIO_OUTPUT_EXTS = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".opus", ".aac"}
IMAGE_OUTPUT_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
MODEL_3D_SUBFOLDERS = ("mesh", "3d")
TEXTURE_MARKERS = ("ultratex_texture_3d_model", "albedo", "roughness", "metallic")


def _local_comfy_path(filename, subfolder="", folder_type="output"):
    root = COMFYUI_OUTPUT_DIR if folder_type == "output" else os.path.join(os.path.dirname(COMFYUI_OUTPUT_DIR), folder_type)
    candidate = os.path.abspath(os.path.join(root, subfolder or "", filename))
    if not candidate.startswith(os.path.abspath(root) + os.sep):
        return None
    return candidate if os.path.isfile(candidate) else None


def _move_local_file_to_media(source_path):
    filename = os.path.basename(source_path)
    local_filename = f"comfy_{uuid.uuid4().hex[:8]}_{secure_filename(filename)}"
    destination = os.path.join(get_generated_media_folder(), local_filename)
    source_size = os.path.getsize(source_path)
    try:
        shutil.move(source_path, destination)
    except OSError as exc:
        if not os.path.isfile(destination) or os.path.getsize(destination) != source_size:
            if os.path.exists(destination):
                os.remove(destination)
            raise
        print(f"ComfyUI output could not be removed after saving: {exc}")
    return f"/generated_media/{local_filename}"


def save_comfy_file_to_media(filename, subfolder="", folder_type="output"):
    ext = os.path.splitext(filename)[1].lower()
    local_source = _local_comfy_path(filename, subfolder, folder_type)
    if local_source:
        try:
            return _move_local_file_to_media(local_source), ext
        except OSError as exc:
            print(f"ComfyUI output could not be moved: {exc}")

    params = urllib.parse.urlencode({
        "filename": filename,
        "subfolder": subfolder,
        "type": folder_type
    })
    file_url = f"{COMFYUI_URL}/view?{params}"
    
    local_filename = f"comfy_{uuid.uuid4().hex[:8]}_{secure_filename(filename)}"
    local_filepath = os.path.join(get_generated_media_folder(), local_filename)
    
    try:
        urllib.request.urlretrieve(file_url, local_filepath)
        if os.path.getsize(local_filepath) > 0:
            return f"/generated_media/{local_filename}", ext
    except Exception:
        pass

    if os.path.exists(local_filepath):
        try:
            os.remove(local_filepath)
        except Exception:
            pass

    return file_url, ext


def _collect_output_entries(outputs):
    entries = []
    seen = set()
    for node_output in (outputs or {}).values():
        if not isinstance(node_output, dict):
            continue
        for key, items in node_output.items():
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                filename = item.get("filename")
                if not filename or not isinstance(filename, str):
                    continue
                subfolder = item.get("subfolder") or ""
                folder_type = item.get("type") or "output"
                relative_path = posixpath.join(subfolder.replace("\\", "/"), filename.replace("\\", "/"))
                identity = (posixpath.normpath(relative_path), folder_type)
                if identity in seen:
                    continue
                seen.add(identity)
                ext = os.path.splitext(filename)[1].lower()
                if ext in MODEL_3D_EXTS:
                    kind = "3d"
                elif ext in VIDEO_OUTPUT_EXTS:
                    kind = "video"
                elif ext in AUDIO_OUTPUT_EXTS:
                    kind = "audio"
                elif ext in IMAGE_OUTPUT_EXTS:
                    kind = "image"
                else:
                    kind = "file"
                entries.append({
                    "key": str(key).lower(),
                    "filename": filename,
                    "subfolder": subfolder,
                    "type": folder_type,
                    "ext": ext,
                    "kind": kind,
                })
    return entries


def _prefer_saved_outputs(entries):
    selected = []
    for kind in ("3d", "video", "audio", "image", "file"):
        group = [entry for entry in entries if entry["kind"] == kind]
        saved = [entry for entry in group if entry["type"] == "output"]
        if kind == "image":
            selected.extend(saved)
        else:
            selected.extend(saved or group)
    return selected


def _scan_recent_3d_outputs(since_time):
    found = []
    for subfolder in MODEL_3D_SUBFOLDERS:
        folder = os.path.join(COMFYUI_OUTPUT_DIR, subfolder)
        if not os.path.isdir(folder):
            continue
        for root, _dirs, files in os.walk(folder):
            for name in files:
                path = os.path.join(root, name)
                if os.path.splitext(name)[1].lower() not in MODEL_3D_EXTS:
                    continue
                try:
                    if os.path.getmtime(path) >= since_time - 5:
                        found.append(path)
                except OSError:
                    continue
    return sorted(found, key=os.path.getmtime)


def _render_3d_element(serve_url, ext):
    is_viewable = ext in VIEWABLE_3D_EXTS
    label = f"3D Model ({ext.lstrip('.').upper()})"
    download_label = f"Download {ext.lstrip('.').upper()}"
    viewer = ""
    if is_viewable:
        viewer = (
            f'<model-viewer src="{serve_url}" camera-controls auto-rotate touch-action="pan-y" shadow-intensity="1" exposure="1" '
            f'style="display:block; width:100%; height:380px; margin-top:10px; border-radius:8px; background:rgba(127,127,127,0.12);"></model-viewer>'
        )
    return (
        f'<div class="glb-download-card" style="margin-top:12px; padding:14px; background:rgba(255,255,255,0.05); border-radius:8px; border:1px solid var(--accent);">'
        f'<i class="fas fa-cube" style="color:var(--accent); margin-right:8px;"></i><b><span>{label}</span></b> '
        f'<a href="{serve_url}" download class="copy-btn" style="position:static; display:inline-flex; align-items:center; gap:6px; margin-left:10px; text-decoration:none;">'
        f'<i class="fas fa-download"></i> <span>{download_label}</span></a>'
        f'{viewer}</div>'
    )


def _render_video_element(serve_url):
    return (
        f'<div style="margin-top:10px;">'
        f'<video controls style="max-width:100%; border-radius:8px;"><source src="{serve_url}">Video load failed.</video><br>'
        f'<a href="{serve_url}" download class="copy-btn" style="position:static; display:inline-block; margin-top:5px; text-decoration:none;"><i class="fas fa-download"></i> Download Video</a>'
        f'</div>'
    )


def _render_audio_element(serve_url):
    return (
        f'<div style="margin-top:10px;">'
        f'<audio controls style="width:100%;"><source src="{serve_url}">Audio load failed.</audio><br>'
        f'<a href="{serve_url}" download class="copy-btn" style="position:static; display:inline-block; margin-top:5px; text-decoration:none;"><i class="fas fa-download"></i> Download Audio</a>'
        f'</div>'
    )


def _render_image_element(serve_url):
    return (
        f'<div style="margin-top:10px;">'
        f'<a href="{serve_url}" target="_blank"><img src="{serve_url}" style="max-width:100%; border-radius:8px;"></a><br>'
        f'<a href="{serve_url}" download class="copy-btn" style="position:static; display:inline-block; margin-top:5px; text-decoration:none;"><i class="fas fa-download"></i> Download Image</a>'
        f'</div>'
    )


def _render_file_element(serve_url, filename):
    safe_name = secure_filename(filename) or "file"
    return (
        f'<div style="margin-top:10px;">'
        f'<a href="{serve_url}" download class="copy-btn" style="position:static; display:inline-block; text-decoration:none;"><i class="fas fa-download"></i> {safe_name}</a>'
        f'</div>'
    )


def build_media_elements(action, outputs, start_time):
    entries = _prefer_saved_outputs(_collect_output_entries(outputs))
    is_3d_action = action == "to 3d model"
    media_elements = []
    model_elements = []

    for entry in entries:
        lowered_name = entry["filename"].lower()
        if is_3d_action and entry["kind"] == "image" and any(marker in lowered_name for marker in TEXTURE_MARKERS):
            continue

        serve_url, ext = save_comfy_file_to_media(entry["filename"], entry["subfolder"], entry["type"])

        if entry["kind"] == "3d":
            model_elements.append(_render_3d_element(serve_url, ext))
        elif entry["kind"] == "video":
            media_elements.append(_render_video_element(serve_url))
        elif entry["kind"] == "audio":
            media_elements.append(_render_audio_element(serve_url))
        elif entry["kind"] == "image":
            media_elements.append(_render_image_element(serve_url))
        else:
            media_elements.append(_render_file_element(serve_url, entry["filename"]))

    if is_3d_action and not model_elements:
        for path in _scan_recent_3d_outputs(start_time):
            try:
                serve_url = _move_local_file_to_media(path)
            except Exception:
                continue
            model_elements.append(_render_3d_element(serve_url, os.path.splitext(path)[1].lower()))

    return model_elements + media_elements

def _upload_image(file_path):
    with open(file_path, 'rb') as f:
        file_data = f.read()

    filename = secure_filename(os.path.basename(file_path))
    boundary = "----WebKitFormBoundary7MA4YWxkTrZu0gW"

    body = (
        f"--{boundary}\r\n"
        f"Content-Disposition: form-data; name=\"image\"; filename=\"{filename}\"\r\n"
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode('utf-8') + file_data + f"\r\n--{boundary}--\r\n".encode('utf-8')

    req = urllib.request.Request(f"{COMFYUI_URL}/upload/image", data=body)
    req.add_header('Content-Type', f'multipart/form-data; boundary={boundary}')

    with urllib.request.urlopen(req, timeout=60) as response:
        return json.loads(response.read()).get("name")


def handle_comfyui_request(action, prompt, file_path=None, chat_id=None, active_streams=None, **kwargs):
    uploaded_filename = None
    has_image = bool(file_path and os.path.exists(file_path))
    
    if has_image:
        try:
            yield "status", "📤 Uploading file to ComfyUI..."
            uploaded_filename = _upload_image(file_path)
            yield "status", f"✅ File uploaded: {uploaded_filename}"
        except Exception as e:
            yield "chunk", f"<br><span style='color:var(--danger)'>File upload error: {str(e)}</span>"
            return

    if action in ["to 3d model", "to outpaint"] and not uploaded_filename:
        yield "chunk", f"<br><span style='color:var(--danger)'>An image is required for {action}.</span>"
        return

    enhanced_prompt = prompt or ""
    extra_params = {}
    bypass_enhancing = kwargs.get("bypass_enhancing", False)
    
    if prompt and prompt.strip():
        if bypass_enhancing and action not in ["to ref video", "to ref image"]:
            enhanced_prompt = prompt
            yield "status", "⚡ Prompt enhancing bypassed..."
        else:
            yield "status", "🧠 AI is enhancing your prompt..."
            try:
                enhanced_prompt, extra_params = enhance_generation_prompt(
                    action,
                    prompt,
                    ai_options=kwargs.get("ai_options"),
                    ai_context=kwargs.get("ai_context"),
                    image_path=file_path if has_image and action in ["to i2i", "to i2v", "to outpaint"] else None,
                    reference_path=kwargs.get("reference_path"),
                )
            except Exception:
                enhanced_prompt = prompt
    
    try:
        workflow = load_workflow(action)

        for node_id, node in workflow.items():
            inputs = node.get("inputs", {})
            meta = node.get("_meta", {})
            title = meta.get("title", "").lower()
            class_type = node.get("class_type", "")
            
            for seed_key in ["seed", "noise_seed"]:
                if seed_key in inputs:
                    inputs[seed_key] = random.randint(1, 999999999999999)
                    
            if class_type == "LoadImage":
                if uploaded_filename:
                    inputs["image"] = uploaded_filename
                elif action not in ["to video", "to i2v", "to i2i"]:
                    raise ValueError(f"An image file is required for this action: {action}")
                    
            if enhanced_prompt and enhanced_prompt.strip() and action != "to outpaint":
                if class_type == "PrimitiveStringMultiline" and "value" in inputs:
                    inputs["value"] = enhanced_prompt
                if "text" in inputs and isinstance(inputs["text"], str):
                    if "negative" not in title and "neg" not in title:
                        inputs["text"] = enhanced_prompt
                if "tags" in inputs and isinstance(inputs["tags"], str):
                    inputs["tags"] = enhanced_prompt
                        
        if action == "to outpaint":
            if "110:75" in workflow:
                workflow["110:75"]["inputs"]["left"] = int(kwargs.get("op_left", 0))
                workflow["110:75"]["inputs"]["right"] = int(kwargs.get("op_right", 0))
                workflow["110:75"]["inputs"]["top"] = int(kwargs.get("op_top", 0))
                workflow["110:75"]["inputs"]["bottom"] = int(kwargs.get("op_bottom", 0))
            if "110:74" in workflow:
                workflow["110:74"]["inputs"]["text"] = enhanced_prompt if enhanced_prompt else ""

    except Exception as e:
        yield "chunk", f"<br><span style='color:var(--danger)'>Workflow processing error: {str(e)}</span>"
        return

    with use_model("comfyui"):
        yield from _queue_and_wait(workflow, action, enhanced_prompt, chat_id, active_streams)


def _queue_and_wait(workflow, action, enhanced_prompt, chat_id=None, active_streams=None):
    global _comfy_has_models
    _comfy_has_models = True
    prompt_id = None
    try:
        yield "status", "🚀 Task added to ComfyUI queue..."
        data = json.dumps({"prompt": workflow}).encode('utf-8')
        req = urllib.request.Request(f"{COMFYUI_URL}/prompt", data=data, headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=10) as response:
            prompt_res = json.loads(response.read())
            prompt_id = prompt_res.get("prompt_id")
    except Exception as e:
        yield "chunk", f"<br><span style='color:var(--danger)'>ComfyUI connection error: {str(e)}</span>"
        return

    if not prompt_id:
        yield "chunk", "<br><span style='color:var(--danger)'>ComfyUI failed to start the process.</span>"
        return

    try:
        start_time = time.time()
        max_wait = 1800
        
        while True:
            if chat_id and active_streams and not active_streams.get(chat_id, True):
                yield "chunk", "\n\n*[Process canceled by user]*"
                return
                
            elapsed = int(time.time() - start_time)
            if elapsed > max_wait:
                yield "chunk", "<br><span style='color:var(--danger)'>Timeout: ComfyUI processing took too long.</span>"
                return
                
            yield "status", f"⏳ ComfyUI rendering... ({elapsed} s)"
            
            try:
                history_req = urllib.request.Request(f"{COMFYUI_URL}/history/{prompt_id}")
                with urllib.request.urlopen(history_req, timeout=5) as h_res:
                    history_data = json.loads(h_res.read())
            except Exception:
                history_data = {}
                
            if prompt_id in history_data:
                yield "status", "📥 Saving outputs to generated_media..."
                outputs = history_data[prompt_id].get("outputs", {})
                media_elements = build_media_elements(action, outputs, start_time)

                if media_elements:
                    prompt_info = f"*Prompt:* `{enhanced_prompt}`\n\n" if enhanced_prompt else ""
                    final_html = f"**🎨 Action Completed:** `{action}`\n\n{prompt_info}" + "\n".join(media_elements)
                    yield "chunk", final_html
                    return
                else:
                    yield "chunk", "<br><span style='color:var(--danger)'>ComfyUI finished but returned no output file.</span>"
                    return
                    
            time.sleep(3)
    except Exception as e:
        yield "chunk", f"<br><span style='color:var(--danger)'>ComfyUI check error: {str(e)}</span>"
        return


_comfy_has_models = False


def free_comfyui_memory():
    global _comfy_has_models
    if not _comfy_has_models:
        return
    try:
        data = json.dumps({"unload_models": True, "free_memory": True}).encode("utf-8")
        req = urllib.request.Request(f"{COMFYUI_URL}/free", data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5):
            pass
        time.sleep(2)
    except Exception as exc:
        print(f"ComfyUI free memory warning: {exc}")
    _comfy_has_models = False


register_model("comfyui", free_comfyui_memory)
