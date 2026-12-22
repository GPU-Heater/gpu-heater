import os
import io
import html
import json
import uuid
import re
import sqlite3
import threading
import queue
import time
from datetime import datetime
import hashlib
import contextvars
from werkzeug.utils import secure_filename
from flask import session, g
from flask import Blueprint, request, jsonify, render_template, Response, stream_with_context, send_from_directory, send_file
from langdetect import detect
import tiktoken

from blueprints.config import VIDEO_EXTS, AUDIO_EXTS, IMAGE_EXTS, DOC_EXTS, TEXT_EXTS, MODEL_3D_INPUT_EXTS, get_upload_folder, get_voices_folder, get_generated_audio_folder, get_generated_docs_folder, get_generated_media_folder
from blueprints.database import get_setting, set_setting, connect_db, init_db, get_chat_options, set_chat_options, get_history_limit, normalize_history_limit
from blueprints.ai_models import generate_tts_audio, tts_engine
from blueprints.utils import get_ollama_client, extract_and_save_context, search_duckduckgo, generate_chat_title, process_video, describe_video_with_ollama, merge_video_analysis, analyze_audio, analyze_3d_model, encode_image_to_base64, cleanup_files, clean_markdown_for_tts, extract_urls, scrape_webpage_content
from blueprints.comfyui import handle_comfyui_request
from blueprints.doc_parser import parse_document
from blueprints.prompt_manager import encode_for_vision
from blueprints.pdf_service import export_chat_pdf_buffer, create_document_pdf
from blueprints.knowledge_base import add_document_to_db, search_knowledge_base, search_news_entries, get_all_sources, delete_document_by_source, get_document_content
from blueprints.archive_service import extract_and_analyze_archive, ARCHIVE_EXTS
from blueprints.archive_search import ARCHIVE_ANSWER_RULES, build_archive_images_block, build_archive_images_context, build_reference_context, build_reference_note, find_reference_image, search_archive_with_images, strip_archive_media
from blueprints.profile_manager import get_profiles, get_profile_password_hash, verify_profile_password, set_profile_password, delete_profile, profile_exists, create_profile, get_active_profile_id, set_active_profile, reset_active_profile, use_profile
from blueprints.ai_context import build_ai_context, build_ollama_options, clear_context_limit, get_model_context_limit, normalize_context_length, resolve_num_ctx
from blueprints.rss_service import start_rss_service, set_busy_checker, user_ingest, request_scan, get_rss_settings, save_rss_settings, get_last_scan, cleanup_old_items, is_valid_feed_url, build_news_context

main_bp = Blueprint('main', __name__)
SERVER_BOOT_ID = uuid.uuid4().hex


@main_bp.before_app_request
def activate_request_profile():
    if session.get("server_boot_id") != SERVER_BOOT_ID:
        session.pop("unlocked_profile_id", None)
        session["server_boot_id"] = SERVER_BOOT_ID
        session.modified = True

    profile_id = session.get("active_profile")

    if not profile_id:
        profile_id = "default"

    if not profile_exists(profile_id):
        profile_id = "default"
        session["active_profile"] = profile_id
        session.modified = True

    g.active_profile_id = profile_id
    g._heater_profile_token = set_active_profile(profile_id)

    path = request.path
    profile_discovery = path == "/api/profiles" and request.method == "GET"
    allowed_while_locked = (
        path == "/"
        or path.startswith("/static/")
        or profile_discovery
        or path == "/api/profiles/switch"
    )
    password_hash = get_profile_password_hash(profile_id)
    if password_hash and session.get("unlocked_profile_id") != profile_id and not allowed_while_locked:
        return jsonify({
            "success": False,
            "error": "This profile is locked.",
            "code": "profile_locked"
        }), 423


@main_bp.teardown_app_request
def restore_request_profile(_error=None):
    reset_active_profile(
        getattr(g, "_heater_profile_token", None)
    )

active_streams = {}
task_queues = {}
is_system_busy = False
active_chat_id = None
active_generation_profile_id = None
last_completed_notification = None

ARCHIVE_REFERENCE_ACTIONS = {
    "to image": "to i2i",
    "to i2i": "to i2i",
    "to ref image": "to i2i",
    "to video": "to i2v",
    "to i2v": "to i2v",
    "to ref video": "to i2v",
}
ARCHIVE_EDIT_ACTIONS = {"to i2i", "to i2v", "to outpaint"}
ARCHIVE_VISION_ACTIONS = {"to ref image", "to ref video"}


try:
    tokenizer = tiktoken.get_encoding("cl100k_base")
except Exception:
    tokenizer = tiktoken.encoding_for_model("gpt-4o")

def calculate_comprehensive_tokens(messages, extra_items=None):
    total_tokens = 0
    breakdown = {"text_tokens": 0, "media_vision_tokens": 0, "extra_tokens": 0}

    for m in messages:
        content = m.get("content", "")
        if content:
            t_count = len(tokenizer.encode(content))
            breakdown["text_tokens"] += t_count
            total_tokens += t_count
        total_tokens += 4

        if "images" in m and isinstance(m["images"], list):
            v_count = len(m["images"]) * 1280
            breakdown["media_vision_tokens"] += v_count
            total_tokens += v_count

    if extra_items:
        for item in extra_items:
            if item:
                e_count = len(tokenizer.encode(str(item)))
                breakdown["extra_tokens"] += e_count
                total_tokens += e_count

    total_tokens += 2
    return total_tokens, breakdown

def fetch_recent_history(conn, chat_id):
    return conn.execute("""
        SELECT role, content FROM (
            SELECT id, role, content, timestamp FROM messages
            WHERE chat_id = ? ORDER BY timestamp DESC LIMIT ?
        ) ORDER BY timestamp ASC
    """, (chat_id, get_history_limit())).fetchall()

def build_history_message(role, content, extra_context=""):
    if role == "assistant":
        content = strip_archive_media(content)
    content += extra_context
    images = [m.group(2) for m in re.finditer(r'!\[.*?\]\((data:image\/[^;]+;base64,([a-zA-Z0-9+/=]+))\)', content)]
    content = re.sub(r'!\[.*?\]\(data:image\/[^;]+;base64,[a-zA-Z0-9+/=]+\)', '\n[User Attached Media]\n', content)
    message = {"role": role, "content": content}
    if images:
        message["images"] = images
    return message

def calculate_num_ctx(input_tokens, num_predict):
    expected_output_margin = num_predict if num_predict > 0 else 8192
    raw_needed_ctx = int((input_tokens + expected_output_margin) * 1.15)
    return resolve_num_ctx(max(8192, ((raw_needed_ctx + 1023) // 1024) * 1024))

def _run_generation_task_in_active_profile(chat_id, messages_for_ollama, num_predict, num_ctx, action, user_prompt, is_new_chat, files_to_cleanup, active_model, ollama_options=None, keep_alive_param="300s", ai_options=None, title_ai_context=None, archive_media=""):
    global is_system_busy, active_chat_id, active_generation_profile_id, last_completed_notification
    full_output = ""
    context_tokens = None
    q = task_queues.get(chat_id)

    if ollama_options is None:
        ollama_options = {"num_predict": num_predict, "num_ctx": num_ctx}

    try:
        client = get_ollama_client()

        if action == "to pdf":
            response = client.chat(model=active_model, messages=messages_for_ollama, stream=True, options=ollama_options, keep_alive=keep_alive_param)
            for chunk in response:
                if chunk.get('done') and chunk.get('prompt_eval_count'):
                    context_tokens = chunk['prompt_eval_count'] + (chunk.get('eval_count') or 0)
                if not active_streams.get(chat_id, True):
                    full_output += "\n\n*[Process canceled by user]*"
                    break
                c = chunk.get('message', {}).get('content', '')
                full_output += c
                if q: q.put(("chunk", c))
            
            if active_streams.get(chat_id, True):
                if q: q.put(("status", "🖨️ Converting to PDF..."))
                pdf_filename = f"document_{uuid.uuid4().hex[:8]}.pdf"
                pdf_filepath = os.path.join(get_generated_docs_folder(), pdf_filename)
                create_document_pdf(full_output, pdf_filepath)
                download_ui = f"\n\n---\n**✅ Process Completed:** <a href='/generated_docs/{pdf_filename}' target='_blank' download style='display:inline-block; margin-top:10px; background-color:#38bdf8; color:white; padding:8px 16px; border-radius:6px; text-decoration:none; font-weight:bold;'><i class='fas fa-file-pdf'></i> Download PDF</a>"
                full_output += download_ui
                if q: q.put(("chunk", download_ui))

        else:
            response = client.chat(model=active_model, messages=messages_for_ollama, stream=True, options=ollama_options, keep_alive=keep_alive_param)
            for chunk in response:
                if chunk.get('done') and chunk.get('prompt_eval_count'):
                    context_tokens = chunk['prompt_eval_count'] + (chunk.get('eval_count') or 0)
                if not active_streams.get(chat_id, True):
                    full_output += "\n\n*[Process canceled by user]*"
                    break
                c = chunk.get('message', {}).get('content', '')
                full_output += c
                if q: q.put(("chunk", c))

        if archive_media and full_output.strip() and active_streams.get(chat_id, True):
            full_output += archive_media
            if q: q.put(("chunk", archive_media))

        context_size = ollama_options["num_ctx"]
        if context_tokens and q:
            q.put(("context", {"used": context_tokens, "total": context_size, "estimated": False}))

        if full_output.strip():
            conn = connect_db()
            conn.execute(
                "INSERT INTO messages (chat_id, role, content, timestamp, context_tokens, context_size) VALUES (?, ?, ?, ?, ?, ?)",
                (chat_id, "assistant", full_output, datetime.now(), context_tokens, context_size),
            )
            
            if is_new_chat:
                summary_context = f"User request: {user_prompt[:1200]}\n\nAssistant response: {full_output[:1800]}"
                smart_title = None
                try:
                    smart_title = generate_chat_title(
                        summary_context,
                        ai_options=ai_options,
                        ai_context=title_ai_context,
                    )
                except Exception as title_error:
                    print(f"Chat title generation failed: {title_error}")

                if not smart_title or len(smart_title.strip()) < 2:
                    smart_title = "Document Draft" if action == "to pdf" else "New Conversation"

                conn.execute("UPDATE chats SET title = ? WHERE id = ?", (smart_title, chat_id))
                if q: q.put(("title_update", {"chat_id": chat_id, "title": smart_title}))

            conn.commit()
            conn.close()

        last_completed_notification = {
            "chat_id": chat_id,
            "profile_id": get_active_profile_id(),
            "time": datetime.now().strftime("%H:%M:%S"),
        }
        if q: q.put(("done", None))

    except Exception as e:
        if q: q.put(("error", str(e)))
    finally:
        cleanup_files(files_to_cleanup)
        is_system_busy = False
        active_chat_id = None
        active_generation_profile_id = None
        active_streams.pop(chat_id, None)
        task_queues.pop(chat_id, None)

def run_generation_task(chat_id, messages_for_ollama, num_predict, num_ctx, action, user_prompt, is_new_chat, files_to_cleanup, active_model, ollama_options=None, keep_alive_param="300s", ai_options=None, title_ai_context=None, profile_id="default", archive_media=""):
    with use_profile(profile_id):
        return _run_generation_task_in_active_profile(
            chat_id, messages_for_ollama, num_predict, num_ctx, action,
            user_prompt, is_new_chat, files_to_cleanup, active_model,
            ollama_options, keep_alive_param, ai_options, title_ai_context, archive_media,
        )


set_busy_checker(lambda: is_system_busy)
start_rss_service()

@main_bp.route("/api/models/list", methods=["GET"])
def list_models():
    client = get_ollama_client()
    try:
        raw_list = client.list()
        models_data = []
        items = raw_list.get('models', []) if isinstance(raw_list, dict) else getattr(raw_list, 'models', [])
        
        for item in items:
            name = item.get('name') if isinstance(item, dict) else getattr(item, 'model', getattr(item, 'name', ''))
            size_bytes = item.get('size', 0) if isinstance(item, dict) else getattr(item, 'size', 0)
            
            size_gb = round(size_bytes / (1024 ** 3), 2) if size_bytes else 0
            
            if name:
                models_data.append({"name": name, "size_gb": size_gb})
                
        return jsonify({"success": True, "models": models_data})
    except Exception as e:
        return jsonify({"success": False, "error": str(e), "models": []})

@main_bp.route("/api/models/pull", methods=["POST"])
def pull_model():
    model_name = request.json.get("model")
    if not model_name: 
        return jsonify({"success": False, "error": "Model name not provided."})
    
    def generate():
        client = get_ollama_client()
        try:
            for progress in client.pull(model_name, stream=True):
                status = progress.get('status', '')
                completed = progress.get('completed', 0)
                total = progress.get('total', 0)
                yield f"data: {json.dumps({'status': status, 'completed': completed, 'total': total})}\n\n"
            clear_context_limit(model_name)
            yield f"data: {json.dumps({'status': 'success'})}\n\n"
        except GeneratorExit:
            pass
        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
            
    return Response(stream_with_context(generate()), mimetype='text/event-stream')

@main_bp.route("/api/models/context", methods=["GET"])
def model_context():
    limit = get_model_context_limit(request.args.get("model") or get_setting("default_model"))
    return jsonify({"success": limit > 0, "limit": limit})

@main_bp.route("/api/models/delete", methods=["POST"])
def delete_model():
    model_name = request.json.get("model")
    try:
        client = get_ollama_client()
        client.delete(model_name)
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

@main_bp.route("/api/rss/archive", methods=["GET"])
def get_rss_archive():
    conn = connect_db()
    conn.row_factory = sqlite3.Row
    archive = [dict(row) for row in conn.execute("SELECT id, title, link, summary, source, added_at, published_at FROM rss_archive ORDER BY COALESCE(published_at, added_at) DESC").fetchall()]
    conn.close()
    return jsonify({"success": True, "data": archive})

@main_bp.route("/api/rss/settings", methods=["GET", "POST"])
def rss_settings():
    if request.method == "POST":
        data = request.json or {}
        try:
            interval = data.get("interval_minutes")
            cleanup = data.get("cleanup_enabled")
            settings = save_rss_settings(
                interval_minutes=int(interval) if interval is not None else None,
                cleanup_enabled=bool(cleanup) if cleanup is not None else None,
            )
        except PermissionError as exc:
            return jsonify({"success": False, "error": "interval_default_only", "message": str(exc)}), 403
        except (TypeError, ValueError) as exc:
            return jsonify({"success": False, "error": "interval_invalid", "message": str(exc)}), 400
        if settings["cleanup_enabled"]:
            with user_ingest():
                cleanup_old_items()
        return jsonify({"success": True, "settings": settings, "last_scan": get_last_scan()})
    return jsonify({"success": True, "settings": get_rss_settings(), "last_scan": get_last_scan()})

@main_bp.route("/api/rss/scan", methods=["POST"])
def rss_scan_now():
    request_scan()
    return jsonify({"success": True})

@main_bp.route("/api/train_url", methods=["POST"])
def api_train_url():
    url = request.json.get("url")
    if not url: return jsonify({"success": False})
    with user_ingest():
        content = scrape_webpage_content(url)
        if not content or content.startswith("["):
            return jsonify({"success": False})
        if not add_document_to_db(content, url):
            return jsonify({"success": False})
    return jsonify({"success": True})

@main_bp.route("/api/rss", methods=["GET", "POST"])
def manage_rss():
    conn = connect_db()
    conn.row_factory = sqlite3.Row
    if request.method == "POST":
        url = str((request.json or {}).get("url") or "").strip()
        if not is_valid_feed_url(url):
            conn.close()
            return jsonify({"success": False, "error": "invalid_url"}), 400
        try:
            conn.execute("INSERT INTO rss_feeds (url, added_at) VALUES (?, ?)", (url, datetime.now()))
            conn.commit()
        except sqlite3.IntegrityError:
            conn.close()
            return jsonify({"success": False, "error": "duplicate"}), 409
        conn.close()
        request_scan()
        return jsonify({"success": True})

    feeds = [dict(row) for row in conn.execute("SELECT id, url FROM rss_feeds").fetchall()]
    conn.close()
    return jsonify(feeds)

@main_bp.route("/api/rss/<int:feed_id>", methods=["DELETE"])
def delete_rss(feed_id):
    conn = connect_db()
    conn.execute("DELETE FROM rss_feeds WHERE id = ?", (feed_id,))
    conn.commit()
    conn.close()
    return jsonify({"success": True})

@main_bp.route("/api/train_document", methods=["POST"])
def train_document():
    uploaded_file = request.files.get("file")
    if not uploaded_file or not uploaded_file.filename:
        return jsonify({"success": False, "error": "Invalid file."})

    with user_ingest():
        fp = os.path.join(get_upload_folder(), secure_filename(uploaded_file.filename))
        uploaded_file.save(fp)
        ext = os.path.splitext(fp)[1].lower()
        file_content = ""
        stored = False

        try:
            if ext in IMAGE_EXTS:
                b64 = encode_image_to_base64(fp)
                client = get_ollama_client()
                prompt = "Extract all text from this image and describe its contents in detail so it can be used for a knowledge base search."
                try:
                    ai_options = get_chat_options()
                    context = build_ai_context(prompt, ai_options)
                    image_prompt = prompt
                    if context:
                        image_prompt += "\n\nOptional reference context (do not let it alter or invent image contents):\n" + context
                    res = client.chat(
                        model=get_setting("default_model"),
                        messages=[{"role": "user", "content": image_prompt, "images": [b64]}],
                        options=build_ollama_options(ai_options, num_predict=1024, num_ctx=8192),
                    )
                    file_content = f"[Image Description: {uploaded_file.filename}]\n" + res['message']['content'].strip()
                except Exception as e:
                    print(f"Image Analysis Error: {e}")
                    file_content = ""
            else:
                file_content = parse_document(fp, ext)

            if file_content:
                stored = add_document_to_db(file_content, uploaded_file.filename)
        finally:
            if os.path.exists(fp):
                os.remove(fp)

    if stored:
        return jsonify({"success": True, "message": f"{uploaded_file.filename} added to knowledge base."})
    if file_content:
        return jsonify({"success": False, "error": "Could not store the document in the knowledge base."})
    return jsonify({"success": False, "error": "Could not extract content from the file."})

@main_bp.route("/api/kb/sources", methods=["GET"])
def get_kb_sources():
    sources = get_all_sources()
    return jsonify({"success": True, "sources": sources})

@main_bp.route("/api/kb/source", methods=["DELETE"])
def delete_kb_source():
    source = request.json.get("source")
    if source:
        delete_document_by_source(source)
        return jsonify({"success": True})
    return jsonify({"success": False, "error": "Source not provided."})

@main_bp.route("/api/kb/source/view", methods=["POST"])
def view_kb_source():
    source = request.json.get("source")
    if source:
        content = get_document_content(source)
        return jsonify({"success": True, "content": content})
    return jsonify({"success": False, "error": "Source not provided."})

@main_bp.route("/api/rss/archive/<int:item_id>", methods=["DELETE"])
def delete_rss_archive_item(item_id):
    conn = connect_db()
    row = conn.execute("SELECT link FROM rss_archive WHERE id = ?", (item_id,)).fetchone()
    conn.execute("DELETE FROM rss_archive WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    if row and row[0]:
        delete_document_by_source(f"RSS_{row[0]}")
    return jsonify({"success": True})

@main_bp.route("/api/system_status", methods=["GET"])
def system_status():
    global last_completed_notification
    completed = last_completed_notification
    if completed and completed.get("profile_id") == get_active_profile_id():
        last_completed_notification = None
    else:
        completed = None
    return jsonify({
        "is_busy": is_system_busy,
        "active_chat_id": active_chat_id,
        "last_completed": completed
    })

@main_bp.route("/api/profiles", methods=["GET", "POST"])
def manage_profiles():
    if request.method == "GET":
        public_profiles = [
            {
                "id": item.get("id"),
                "name": item.get("name") or item.get("id"),
                "created_at": item.get("created_at"),
                "has_password": bool(item.get("password_hash"))
            }
            for item in get_profiles()
        ]
        return jsonify({
            "profiles": public_profiles,
            "active_profile": get_active_profile_id()
        })

    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    password = str(data.get("password") or "")
    confirm_password = str(data.get("confirm_password") or "")
    if password and password != confirm_password:
        return jsonify({"success": False, "error": "Profile passwords do not match."}), 400
    try:
        profile_id = create_profile(name, password=password or None)
        with use_profile(profile_id):
            init_db()
            for folder_getter in (get_upload_folder, get_voices_folder, get_generated_audio_folder, get_generated_docs_folder, get_generated_media_folder):
                folder_getter()
        return jsonify({"success": True, "profile_id": profile_id})
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@main_bp.route("/api/profiles/switch", methods=["POST"])
def switch_profile():
    global is_system_busy

    if is_system_busy:
        return jsonify({
            "success": False,
            "error": "There is an active process running in the background. Please wait for it to finish."
        }), 409

    data = request.get_json(silent=True) or {}
    profile_id = str(data.get("profile_id", "")).strip()

    if not profile_id or not profile_exists(profile_id):
        return jsonify({
            "success": False,
            "error": "Profile not found."
        }), 404

    password_hash = get_profile_password_hash(profile_id)
    already_unlocked = session.get("unlocked_profile_id") == profile_id
    if password_hash and not already_unlocked:
        if not verify_profile_password(profile_id, data.get("password", "")):
            return jsonify({
                "success": False,
                "error": "Incorrect profile password.",
                "code": "password_required"
            }), 401

    with use_profile(profile_id):
        init_db()

    session["active_profile"] = profile_id
    session["unlocked_profile_id"] = profile_id
    session.modified = True

    old_token = getattr(g, "_heater_profile_token", None)
    reset_active_profile(old_token)
    g._heater_profile_token = set_active_profile(profile_id)
    g.active_profile_id = profile_id

    return jsonify({
        "success": True,
        "active_profile": profile_id
    })


@main_bp.route("/api/profiles/delete", methods=["POST"])
def remove_profile():
    global is_system_busy
    data = request.get_json(silent=True) or {}
    profile_id = str(data.get("profile_id", "")).strip()

    if not profile_id or profile_id != get_active_profile_id():
        return jsonify({
            "success": False,
            "error": "Only the active profile can be deleted from its own settings."
        }), 403

    if profile_id == get_active_profile_id() and is_system_busy:
        return jsonify({"success": False, "error": "An active process is running."}), 409

    if profile_id == get_active_profile_id():
        default_password_hash = get_profile_password_hash("default")
        if default_password_hash and session.get("unlocked_profile_id") != "default":
            if not verify_profile_password("default", data.get("fallback_password", "")):
                return jsonify({
                    "success": False,
                    "error": "The default profile is password protected.",
                    "code": "default_password_required"
                }), 401

        with use_profile("default"):
            init_db()
        session["active_profile"] = "default"
        session["unlocked_profile_id"] = "default"
        session.modified = True
        old_token = getattr(g, "_heater_profile_token", None)
        reset_active_profile(old_token)
        g._heater_profile_token = set_active_profile("default")
        g.active_profile_id = "default"

    try:
        delete_profile(profile_id)
        return jsonify({
            "success": True,
            "active_profile": get_active_profile_id()
        })
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@main_bp.route("/api/profiles/password", methods=["POST"])
def update_profile_password():
    data = request.get_json(silent=True) or {}
    profile_id = get_active_profile_id()
    remove_password = data.get("remove") is True
    password = str(data.get("password") or "")
    confirm_password = str(data.get("confirm_password") or "")

    if remove_password:
        set_profile_password(profile_id, None)
        session["unlocked_profile_id"] = profile_id
        return jsonify({"success": True, "has_password": False})

    if not password or len(password) < 4:
        return jsonify({"success": False, "error": "Profile password must be at least 4 characters."}), 400
    if password != confirm_password:
        return jsonify({"success": False, "error": "Profile passwords do not match."}), 400

    set_profile_password(profile_id, password)
    session["unlocked_profile_id"] = profile_id
    return jsonify({"success": True, "has_password": True})


@main_bp.route("/")
def index():
    return render_template('index.html')

@main_bp.route("/api/chat-options", methods=["GET", "POST"])
def manage_chat_options():
    if request.method == "GET":
        return jsonify(get_chat_options())

    data = request.get_json(silent=True) or {}
    options = set_chat_options(data)
    return jsonify({"success": True, "options": options})


@main_bp.route("/api/settings", methods=["GET", "POST"])
def manage_settings():
    setting_keys = [
        "system_prompt", 
        "personal_context", 
        "tts_voice", 
        "timeout_enabled", 
        "timeout_sec",
        "default_model",
        "model_unload_timeout",
        "context_length",
        "history_limit_enabled",
        "history_limit",
        "archive_reader_url"
    ]
    
    if request.method == "POST":
        data = request.json or {}
        if "context_length" in data:
            data["context_length"] = normalize_context_length(data["context_length"])
        if "history_limit" in data:
            data["history_limit"] = normalize_history_limit(data["history_limit"])
        for k in setting_keys:
            if k in data:
                set_setting(k, str(data[k]))
        return jsonify({"success": True})
        
    return jsonify({k: get_setting(k) for k in setting_keys})

@main_bp.route("/api/voices", methods=["GET", "POST"])
def manage_voices():
    if request.method == "GET":
        files = [f for f in os.listdir(get_voices_folder()) if f.endswith('.wav')]
        return jsonify(files)
    
    if request.method == "POST":
        file = request.files.get("voice_file")
        if file and file.filename.lower().endswith('.wav'):
            safe_name = secure_filename(file.filename)
            filepath = os.path.join(get_voices_folder(), safe_name)
            file.save(filepath)
            return jsonify({"success": True, "filename": safe_name})
        return jsonify({"success": False, "error": "Invalid file format. Only .wav is accepted."}), 400

@main_bp.route("/api/tts", methods=["POST"])
def generate_tts():
    if not tts_engine:
        return jsonify({"success": False, "error": "Chatterbox model is not installed on the server."}), 500
        
    raw_text = request.json.get("text", "")
    if not raw_text:
        return jsonify({"success": False, "error": "No text provided to read."}), 400
        
    voice_filename = get_setting("tts_voice")
    if not voice_filename:
        return jsonify({"success": False, "error": "You must select a Reference Voice in settings."}), 400
        
    speaker_wav = os.path.join(get_voices_folder(), voice_filename)
    if not os.path.exists(speaker_wav):
        return jsonify({"success": False, "error": f"Selected voice ({voice_filename}) not found."}), 400

    clean_text = clean_markdown_for_tts(raw_text)
    if len(clean_text) < 2:
        return jsonify({"success": False, "error": "Could not extract readable clean text."}), 400

    try:
        detected_lang = detect(clean_text)
    except Exception:
        detected_lang = "en"

    try:
        text_hash = hashlib.md5(f"{clean_text}_{detected_lang}_{voice_filename}".encode('utf-8')).hexdigest()
        output_filename = f"tts_{text_hash}.wav"
        output_filepath = os.path.join(get_generated_audio_folder(), output_filename)
        
        if not os.path.exists(output_filepath):
            generate_tts_audio(clean_text, detected_lang, speaker_wav, output_filepath)
        return jsonify({"success": True, "audio_url": f"/generated_audio/{output_filename}"})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@main_bp.route('/generated_audio/<path:filename>')
def serve_audio(filename):
    return send_from_directory(get_generated_audio_folder(), filename)

@main_bp.route('/generated_docs/<path:filename>')
def serve_doc(filename):
    return send_from_directory(get_generated_docs_folder(), filename)

@main_bp.route('/generated_media/<path:filename>')
def serve_generated_media(filename):
    return send_from_directory(get_generated_media_folder(), filename)

@main_bp.route("/api/chats", methods=["GET"])
def get_chats():
    conn = connect_db()
    conn.row_factory = sqlite3.Row
    query = (request.args.get("q") or "").strip()
    if query:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        rows = conn.execute(
            """SELECT c.id, c.title, c.is_pinned
               FROM chats AS c
               WHERE c.title LIKE ? ESCAPE '\\'
                  OR EXISTS (
                      SELECT 1 FROM messages AS m
                      WHERE m.chat_id = c.id AND m.content LIKE ? ESCAPE '\\'
                  )
               ORDER BY c.is_pinned DESC, c.created_at DESC""",
            (pattern, pattern),
        ).fetchall()
    else:
        rows = conn.execute("SELECT id, title, is_pinned FROM chats ORDER BY is_pinned DESC, created_at DESC").fetchall()
    chats = [dict(row) for row in rows]
    conn.close()
    return jsonify(chats)

@main_bp.route("/api/chat/<int:chat_id>", methods=["GET", "DELETE", "PUT"])
def manage_chat(chat_id):
    conn = connect_db()
    conn.row_factory = sqlite3.Row
    if not conn.execute("SELECT 1 FROM chats WHERE id = ?", (chat_id,)).fetchone():
        conn.close()
        return jsonify({"success": False, "error": "Chat not found in the active profile."}), 404

    if request.method == "GET":
        msgs = [dict(row) for row in conn.execute("SELECT id, role, content FROM messages WHERE chat_id = ? ORDER BY timestamp ASC", (chat_id,)).fetchall()]
        conn.close()
        return jsonify(msgs)
        
    elif request.method == "PUT":
        data = request.json
        if "title" in data:
            conn.execute("UPDATE chats SET title = ? WHERE id = ?", (data["title"], chat_id))
        if "is_pinned" in data:
            conn.execute("UPDATE chats SET is_pinned = ? WHERE id = ?", (data["is_pinned"], chat_id))
        conn.commit()
        conn.close()
        return jsonify({"success": True})
        
    conn.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
    conn.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
    conn.commit()
    conn.close()
    return jsonify({"success": True})

@main_bp.route("/api/chat/<int:chat_id>/context", methods=["GET"])
def chat_context(chat_id):
    conn = connect_db()
    last = conn.execute(
        "SELECT context_tokens, context_size FROM messages WHERE chat_id = ? ORDER BY timestamp DESC LIMIT 1",
        (chat_id,),
    ).fetchone()
    history = fetch_recent_history(conn, chat_id)
    conn.close()
    if not last:
        return jsonify({"used": 0, "total": 0, "estimated": True})

    configured = normalize_context_length(get_setting("context_length"))
    if last[0]:
        total = resolve_num_ctx(last[1]) if configured else last[1]
        return jsonify({"used": last[0], "total": total, "estimated": False})

    options = get_chat_options()
    system_prompt = get_setting("system_prompt")
    if options["useContext"]:
        system_prompt += "\n" + get_setting("personal_context")
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(build_history_message(role, content) for role, content in history)
    used, _breakdown = calculate_comprehensive_tokens(messages)
    total = calculate_num_ctx(used, -1 if options["unlimitedToken"] else 4096)
    return jsonify({"used": used, "total": total, "estimated": True})

@main_bp.route("/api/message/<int:msg_id>", methods=["DELETE", "PUT"])
def manage_message(msg_id):
    conn = connect_db()
    if not conn.execute("SELECT 1 FROM messages WHERE id = ?", (msg_id,)).fetchone():
        conn.close()
        return jsonify({"success": False, "error": "Message not found in the active profile."}), 404
    conn.execute(
        "UPDATE messages SET context_tokens = NULL, context_size = NULL WHERE chat_id = (SELECT chat_id FROM messages WHERE id = ?)",
        (msg_id,),
    )
    if request.method == "DELETE":
        conn.execute("DELETE FROM messages WHERE id = ?", (msg_id,))
    elif request.method == "PUT":
        conn.execute("UPDATE messages SET content = ? WHERE id = ?", (request.json.get("content"), msg_id))
    conn.commit()
    conn.close()
    return jsonify({"success": True})

@main_bp.route("/api/cancel/<int:chat_id>", methods=["POST"])
def cancel_stream(chat_id):
    global is_system_busy, active_chat_id, active_generation_profile_id
    if (not is_system_busy or active_chat_id != chat_id
            or active_generation_profile_id != get_active_profile_id()):
        return jsonify({"success": False, "error": "No matching active process exists in this profile."}), 404
    active_streams[chat_id] = False
    return jsonify({"success": True})

@main_bp.route("/api/export_chat/<int:chat_id>")
def export_chat_pdf_route(chat_id):
    conn = connect_db()
    c = conn.cursor()
    c.execute("SELECT title FROM chats WHERE id = ?", (chat_id,))
    chat_row = c.fetchone()
    if not chat_row:
        conn.close()
        return "Chat not found", 404
    chat_title = chat_row[0]
    
    msgs = conn.execute("SELECT role, content FROM messages WHERE chat_id = ? ORDER BY timestamp ASC", (chat_id,)).fetchall()
    conn.close()

    pdf_bytes = export_chat_pdf_buffer(chat_title, msgs)
    return send_file(io.BytesIO(pdf_bytes), download_name=f"Chat_{chat_title[:15]}.pdf", as_attachment=True, mimetype='application/pdf')

@main_bp.route("/api/analyze_code", methods=["POST"])
def analyze_code():
    req_data = request.get_json(silent=True)
    code = req_data.get("code", "") if req_data else ""
    if not code: return jsonify({"ext": ".txt"})
    
    prompt = "Review the following code and return ONLY the most appropriate file extension (e.g., .py, .html, .js, .json). Do not add any extra words, punctuation, or explanations.\n\nCode:\n" + code[:1000] 
    try:
        ai_options = get_chat_options()
        context = build_ai_context(code[:1000], ai_options)
        client = get_ollama_client()
        res = client.chat(
            model=get_setting("default_model"),
            messages=[{"role": "user", "content": prompt + ("\n\n" + context if context else "")}],
            options=build_ollama_options(ai_options, num_predict=10, num_ctx=4096),
        )
        ext = res['message']['content'].strip().split()[0].lower()
        if not ext.startswith('.'): 
            ext = '.' + ext
        return jsonify({"ext": ext})
    except Exception:
        return jsonify({"ext": ".txt"})

@main_bp.route("/api/generate_stream", methods=["POST"])
def generate_stream():
    global is_system_busy, active_chat_id, active_generation_profile_id
    
    if is_system_busy:
        return jsonify({"error": "BUSY", "message": "There is an active process running in the background. Please wait for it to finish."}), 429

    request_profile_id = get_active_profile_id()
    user_prompt = request.form.get("prompt", "")
    action = request.form.get("action", "analyze")
    chat_id = request.form.get("chatId")
    chat_id = int(chat_id) if chat_id and chat_id != 'null' else None
    
    saved_options = get_chat_options()

    def read_option(form_key, option_key):
        value = request.form.get(form_key)
        if value is None:
            return saved_options.get(option_key, False)
        return str(value).lower() == "true"

    active_ai_options = {
        "webSearch": read_option("webSearch", "webSearch"),
        "archiveSearch": read_option("archiveSearch", "archiveSearch"),
        "useKnowledgeBase": read_option("useKnowledgeBase", "useKnowledgeBase"),
        "useNews": read_option("useNews", "useNews"),
        "useContext": read_option("useContext", "useContext"),
        "autoLearn": read_option("autoLearn", "autoLearn"),
        "unlimitedToken": read_option("unlimitedToken", "unlimitedToken"),
        "bypassEnhancing": read_option("bypassEnhancing", "bypassEnhancing"),
    }
    active_ai_options = set_chat_options(active_ai_options)
    web_search_enabled = active_ai_options["webSearch"]
    use_context = active_ai_options["useContext"]
    auto_learn = active_ai_options["autoLearn"]
    unlimited_token = active_ai_options["unlimitedToken"]
    use_knowledge_base = active_ai_options["useKnowledgeBase"]
    use_news = active_ai_options["useNews"]

    uploaded_files = request.files.getlist("file")
    saved_file_paths = []
    for uploaded_file in uploaded_files:
        if uploaded_file and uploaded_file.filename != '':
            fp = os.path.join(get_upload_folder(), secure_filename(uploaded_file.filename))
            uploaded_file.save(fp)
            saved_file_paths.append((fp, uploaded_file.filename))
            
    is_system_busy = True
    active_chat_id = chat_id
    active_generation_profile_id = request_profile_id

    def stream_generator():
        nonlocal chat_id
        global is_system_busy, active_chat_id, active_generation_profile_id

        stream_profile_token = set_active_profile(request_profile_id)
        files_to_cleanup = []
        thread_started = False
        
        try:
            yield f"data: {json.dumps({'status': '⏳ Preparing request...'})}\n\n"
            
            transcribed_text, audio_types, file_text_content = "", "", ""
            base64_images = []
            has_media_analysis = False
            
            for fp, filename in saved_file_paths:
                files_to_cleanup.append(fp)
                
                ext = os.path.splitext(fp)[1].lower()
            
                if ext in VIDEO_EXTS:
                    yield f"data: {json.dumps({'status': '🎬 Preparing video stream...'})}\n\n"
                    video_data = process_video(fp)
                    files_to_cleanup.append(video_data.get("frame_dir"))
                    video_speech, video_sounds = "", ""
                    if video_data.get("audio_path"):
                        files_to_cleanup.append(video_data["audio_path"])
                        yield f"data: {json.dumps({'status': '🎙️ Qwen2-Audio is listening to the video soundtrack...'})}\n\n"
                        video_speech, video_sounds = analyze_audio(video_data["audio_path"])
                    visual_description = ""
                    if video_data.get("frames"):
                        yield f"data: {json.dumps({'status': '👁️ Sending video to the vision model...'})}\n\n"
                        try:
                            visual_description = describe_video_with_ollama(video_data, user_prompt, active_ai_options)
                        except Exception as video_error:
                            visual_description = f"[Video vision analysis failed: {video_error}]"
                    file_text_content += merge_video_analysis(filename, visual_description, video_speech, video_sounds, video_data.get("duration", 0.0))
                    has_media_analysis = True

                elif ext in AUDIO_EXTS:
                    yield f"data: {json.dumps({'status': '🎙️ Qwen2-Audio is analyzing the audio file...'})}\n\n"
                    t_text, a_types = analyze_audio(fp)
                    if t_text:
                        transcribed_text += f"\n[{filename}] {t_text}"
                    if a_types:
                        audio_types += f"\n[{filename}] {a_types}"
                    has_media_analysis = True
                        
                elif ext in IMAGE_EXTS:
                    yield f"data: {json.dumps({'status': '🖼️ Buffering image...'})}\n\n"
                    base64_images.append(encode_image_to_base64(fp))

                elif ext in MODEL_3D_INPUT_EXTS:
                    yield f"data: {json.dumps({'status': '🧊 Analyzing 3D model...'})}\n\n"
                    render_path = fp + ".render.png"
                    files_to_cleanup.append(render_path)
                    model_text, model_render = analyze_3d_model(fp, filename, render_path)
                    file_text_content += model_text
                    if model_render:
                        base64_images.append(encode_image_to_base64(model_render))

                elif any(fp.lower().endswith(a_ext) for a_ext in ARCHIVE_EXTS):
                    yield f"data: {json.dumps({'status': '📦 Unpacking archive and analyzing structure...'})}\n\n"
                    archive_data = extract_and_analyze_archive(fp)
                    file_text_content += f"\n\n--- Archive: {filename} ---\n" + archive_data

                elif ext in DOC_EXTS:
                    yield f"data: {json.dumps({'status': '📄 Reading document...'})}\n\n"
                    file_text_content += f"\n\n--- {filename} ---\n" + parse_document(fp, ext)

                elif ext in TEXT_EXTS:
                    try:
                        with open(fp, 'r', encoding='utf-8') as f:
                            file_text_content += f"\n\n--- {filename} ---\n" + f.read()
                    except Exception as e:
                        file_text_content += f"\n\n--- {filename} ---\n[File read error: {e}]"
        
            db_prompt = user_prompt
            if action != "analyze":
                db_prompt = f"[{action.upper()} Request]\n" + db_prompt
                
            if file_text_content: db_prompt += f"\n\n[File Content]:\n{file_text_content}"
            if audio_types.strip(): db_prompt += f"\n\n[Detected Sounds]: {audio_types.strip()}"
            if transcribed_text.strip(): db_prompt += f"\n\n[Speech Transcript]: {transcribed_text.strip()}"
            for b64 in base64_images: db_prompt += f"\n\n![Attached Image](data:image/jpeg;base64,{b64})"

            conn = connect_db()
            c = conn.cursor()

            if chat_id is not None and not c.execute("SELECT 1 FROM chats WHERE id = ?", (chat_id,)).fetchone():
                conn.close()
                raise ValueError("The selected chat does not belong to the active profile.")

            is_new_chat = False
            if not chat_id:
                is_new_chat = True
                temp_title = "New Chat"
                c.execute("INSERT INTO chats (title, created_at, is_pinned) VALUES (?, ?, ?)", (temp_title, datetime.now(), 0))
                chat_id = c.lastrowid
                active_chat_id = chat_id
            
            c.execute("INSERT INTO messages (chat_id, role, content, timestamp) VALUES (?, ?, ?, ?)", (chat_id, "user", db_prompt, datetime.now()))
            conn.commit()

            history = fetch_recent_history(conn, chat_id)
            conn.close()

            yield f"data: {json.dumps({'chat_id': chat_id})}\n\n"
            active_streams[chat_id] = True
            
            if action != "analyze" and action != "to pdf":
                comfy_prompt = user_prompt
                comfy_action = action
                comfy_file_path = files_to_cleanup[0] if files_to_cleanup else None

                comfy_context_prompt = user_prompt or "Describe the attached media for a generation prompt."
                comfy_kwargs = {
                    "bypass_enhancing": active_ai_options["bypassEnhancing"],
                    "ai_options": active_ai_options,
                }

                archive_reference = None
                context_options = active_ai_options
                edits_user_image = bool(base64_images) and (
                    action in ARCHIVE_VISION_ACTIONS
                    or (action in ARCHIVE_EDIT_ACTIONS and not active_ai_options["bypassEnhancing"])
                )
                reference_action = ARCHIVE_REFERENCE_ACTIONS.get(action) if not saved_file_paths else None
                if active_ai_options["archiveSearch"] and user_prompt.strip() and (reference_action or edits_user_image):
                    context_options = {**active_ai_options, "archiveSearch": False}
                    yield f"data: {json.dumps({'status': '🗃️ Searching the archive for a reference image...'})}\n\n"
                    try:
                        archive_reference = find_reference_image(user_prompt, editing=edits_user_image)
                    except Exception as reference_error:
                        yield f"data: {json.dumps({'status': f'Archive reference unavailable: {html.escape(str(reference_error))}'})}\n\n"
                    else:
                        if archive_reference:
                            if edits_user_image:
                                comfy_kwargs["reference_path"] = archive_reference["local_path"]
                            else:
                                comfy_action = reference_action
                                comfy_file_path = archive_reference["local_path"]
                            reference_name = html.escape(str(archive_reference.get("name") or ""))
                            yield f"data: {json.dumps({'status': f'🖼️ Archive reference: {reference_name}'})}\n\n"
                        else:
                            yield f"data: {json.dumps({'status': 'No suitable archive image was found, continuing without a reference.'})}\n\n"

                if not archive_reference and not saved_file_paths:
                    comfy_action = {"to i2i": "to image", "to i2v": "to video"}.get(action, action)

                if archive_reference:
                    comfy_kwargs["ai_context"] = build_ai_context(
                        comfy_context_prompt, context_options
                    ) + build_reference_context(archive_reference, user_has_image=edits_user_image)
                else:
                    comfy_kwargs["ai_context"] = build_ai_context(comfy_context_prompt, context_options)

                if action == "to outpaint":
                    comfy_kwargs["op_left"] = request.form.get("op_left", 0)
                    comfy_kwargs["op_right"] = request.form.get("op_right", 0)
                    comfy_kwargs["op_top"] = request.form.get("op_top", 0)
                    comfy_kwargs["op_bottom"] = request.form.get("op_bottom", 0)

                if action in ["to ref video", "to ref image"] and (edits_user_image or not archive_reference):
                    yield f"data: {json.dumps({'status': '👁️ Vision AI is analyzing the reference image...'})}\n\n"
                    
                    vision_sys_prompt = (
                        "You are an expert AI prompt engineer. Describe the attached reference image in extreme, meticulous detail "
                        "(subjects, lighting, composition, colors, mood). Then, seamlessly integrate the user's custom request into "
                        "this description to form a single, comprehensive Text-to-Video/Image generation prompt. "
                        "Return ONLY the final prompt text without any conversational filler."
                    )
                    vision_context = comfy_kwargs.get("ai_context", "")
                    if vision_context:
                        vision_sys_prompt += "\n\n" + vision_context
                    
                    v_messages = [
                        {"role": "system", "content": vision_sys_prompt},
                        {"role": "user", "content": user_prompt if user_prompt else "Describe this image in detail for recreation."}
                    ]
                    
                    vision_images = list(base64_images)
                    if archive_reference:
                        vision_images.append(encode_for_vision(archive_reference["local_path"]))
                        v_messages[0]["content"] += (
                            "\n\nThe last attached image is an additional reference from the local archive. "
                            "Combine it with the user's image as the request demands."
                        )
                    if vision_images:
                        v_messages[1]["images"] = vision_images
                        
                    try:
                        v_predict = -1 if unlimited_token else 8192
                        v_ctx = 16384
                        
                        client = get_ollama_client()
                        v_res = client.chat(
                            model=get_setting("default_model"),
                            messages=v_messages,
                            options=build_ollama_options(active_ai_options, num_predict=v_predict, num_ctx=v_ctx),
                        )
                        comfy_prompt = v_res['message']['content'].strip()
                        
                        comfy_action = "to video" if action == "to ref video" else "to image"
                        comfy_file_path = None 
                        
                    except Exception as e:
                        yield f"data: {json.dumps({'status': f'Vision Error: {str(e)}'})}\n\n"

                yield f"data: {json.dumps({'status': f'Starting ComfyUI ({comfy_action})...'})}\n\n"
                final_res = ""
                
                for msg_type, msg_content in handle_comfyui_request(comfy_action, comfy_prompt, comfy_file_path, chat_id, active_streams, **comfy_kwargs):
                    if msg_type == "status":
                        yield f"data: {json.dumps({'status': msg_content})}\n\n"
                    elif msg_type == "chunk":
                        final_res = msg_content
                        yield f"data: {json.dumps({'chunk': final_res})}\n\n"

                if archive_reference and "Action Completed" in final_res:
                    reference_note = build_reference_note(archive_reference, user_prompt)
                    final_res += reference_note
                    yield f"data: {json.dumps({'chunk': reference_note})}\n\n"
                
                conn2 = connect_db()
                conn2.execute("INSERT INTO messages (chat_id, role, content, timestamp) VALUES (?, ?, ?, ?)", (chat_id, "assistant", final_res, datetime.now()))
                if is_new_chat:
                    title_context = f"User request: {user_prompt[:1200]}\n\nAssistant result: {final_res[:1800]}"
                    smart_title = generate_chat_title(
                        title_context,
                        ai_options=active_ai_options,
                        ai_context=comfy_kwargs.get("ai_context"),
                    )
                    if not smart_title or len(smart_title.strip()) < 2:
                        smart_title = "Media Generation"
                    conn2.execute("UPDATE chats SET title = ? WHERE id = ?", (smart_title, chat_id))
                    yield f"data: {json.dumps({'title_update': {'chat_id': chat_id, 'title': smart_title}})}\n\n"
                conn2.commit()
                conn2.close()
                
                cleanup_files(files_to_cleanup)
                is_system_busy = False
                active_chat_id = None
                active_generation_profile_id = None
                yield "data: [DONE]\n\n"
                return
            
            if auto_learn and user_prompt:
                threading.Thread(target=contextvars.copy_context().run, args=(extract_and_save_context, user_prompt), daemon=True).start()
                
            found_urls = extract_urls(user_prompt)
            scraped_url_context = ""
            
            if found_urls:
                target_url = found_urls[0]
                yield f"data: {json.dumps({'status': f'🌐 Reading webpage: {target_url[:35]}...'})}\n\n"
                page_content = scrape_webpage_content(target_url)
                scraped_url_context = f"\n\n[Webpage Content from {target_url}]:\n{page_content}\n"

            search_context = ""
            if web_search_enabled and user_prompt and not found_urls:
                yield f"data: {json.dumps({'status': '🌐 Searching the web...'})}\n\n"
                sr = search_duckduckgo(user_prompt)
                if sr:
                    search_context = f"\n\n[Web Search Results]:\n{sr}\nConsider the above information in your answer."

            combined_web_context = scraped_url_context + search_context

            archive_context, archive_media = "", ""
            if active_ai_options["archiveSearch"] and user_prompt:
                yield f"data: {json.dumps({'status': '🗃️ Searching the external archive...'})}\n\n"
                try:
                    archive_answer, archive_language, archive_images = search_archive_with_images(user_prompt)
                    if archive_answer:
                        archive_context = f"\n\n[Archive Search Results (language: {archive_language})]:\n{archive_answer}\nUse these results as additional reference material.\n{ARCHIVE_ANSWER_RULES}"
                        archive_media, shown_images = build_archive_images_block(archive_images, archive_language)
                        archive_context += build_archive_images_context(shown_images)
                    else:
                        yield f"data: {json.dumps({'status': 'Archive search returned no results.'})}\n\n"
                except Exception as archive_error:
                    yield f"data: {json.dumps({'status': f'Archive search unavailable: {str(archive_error)}'})}\n\n"

            knowledge_context = ""
            if use_knowledge_base and user_prompt:
                yield f"data: {json.dumps({'status': '📚 Searching knowledge base...'})}\n\n"
                found_docs = search_knowledge_base(user_prompt)
                if found_docs:
                    knowledge_context = f"\n\n[Trained Knowledge Base Data]:\n{found_docs}\n(CRITICAL INSTRUCTION: Use the above trained data to formulate your response. DO NOT mention that you retrieved this information from a document, database, or knowledge base unless the user explicitly commands you to specify your source. Incorporate the information naturally.)"
            news_context = ""
            if use_news and user_prompt:
                yield f"data: {json.dumps({'status': '📰 Searching RSS news...'})}\n\n"
                try:
                    found_news = build_news_context(search_news_entries(user_prompt), web_search=web_search_enabled)
                    if found_news:
                        news_context = f"\n\n[RSS News Data]:\n{found_news}\n(Use these news items as up-to-date reference material when relevant. Mention the source link when you rely on a specific news item.)"
                except Exception as news_error:
                    print(f"RSS news context error: {news_error}")
            combined_web_context = scraped_url_context + search_context + archive_context + knowledge_context + news_context
            title_ai_context = combined_web_context
            if use_context:
                title_personal_context = get_setting("personal_context")
                if title_personal_context and title_personal_context.strip():
                    title_ai_context += "\n\n[Known User Context]\n" + title_personal_context.strip()

            messages_for_ollama = []
            
            base_sys = ""
            if action == "to pdf":
                base_sys = "You are an expert document writer. Convert the user's topic or data into a professional, well-structured, detailed Markdown report with headers, paragraphs, and tables if necessary. Do not include any conversational greeting or confirmation, just start writing the document."
            else:
                base_sys = get_setting("system_prompt")
                
                if has_media_analysis:
                    base_sys += "\n\nYou are a universal AI assistant. Accept the [Speech Transcript], [Detected Sounds] and [Visual Analysis] sections provided to you as raw facts about the attached media. Combine them into one coherent understanding and do not try to correct the transcript with internal bias."

            if use_context:
                p_ctx = get_setting("personal_context")
                if p_ctx.strip():
                    base_sys += f"\n\nKNOWN FACTS ABOUT USER:\n{p_ctx}"

            if base_sys.strip(): 
                messages_for_ollama.append({"role": "system", "content": base_sys.strip()})

            for idx, row in enumerate(history):
                extra_context = combined_web_context if idx == len(history) - 1 else ""
                messages_for_ollama.append(build_history_message(row[0], row[1], extra_context))

            active_model = get_setting("default_model")

            actual_input_tokens, token_breakdown = calculate_comprehensive_tokens(messages_for_ollama)

            if unlimited_token:
                num_predict = -1 
            elif action == "to pdf":
                num_predict = 8192
            else:
                num_predict = 4096

            num_ctx = calculate_num_ctx(actual_input_tokens, num_predict)

            unload_timeout_sec = get_setting("model_unload_timeout") or "300"
            keep_alive_param = f"{unload_timeout_sec}s"

            status_text = f"🤖 Scanned: {actual_input_tokens} tokens | Context: {num_ctx} | Predict: {num_predict} | Unload: {keep_alive_param}"
            yield f"data: {json.dumps({'status': status_text})}\n\n"
            yield f"data: {json.dumps({'context': {'used': actual_input_tokens, 'total': num_ctx, 'estimated': True}})}\n\n"

            ollama_options = build_ollama_options(active_ai_options, num_predict=num_predict, num_ctx=num_ctx)

            q = queue.Queue()
            task_queues[chat_id] = q
            
            request_context = contextvars.copy_context()
            t = threading.Thread(
                target=request_context.run,
                args=(run_generation_task, chat_id, messages_for_ollama, num_predict, num_ctx, action, user_prompt, is_new_chat, files_to_cleanup, active_model, ollama_options, keep_alive_param, active_ai_options, title_ai_context, request_profile_id, archive_media),
                daemon=True
            )
            t.start()
            thread_started = True

            while True:
                try:
                    msg_type, content = q.get(timeout=2.0)
                    if msg_type == "done":
                        break
                    elif msg_type == "error":
                        yield f"data: {json.dumps({'error': content})}\n\n"
                        break
                    elif msg_type == "status":
                        yield f"data: {json.dumps({'status': content})}\n\n"
                    elif msg_type == "chunk":
                        yield f"data: {json.dumps({'chunk': content})}\n\n"
                    elif msg_type == "context":
                        yield f"data: {json.dumps({'context': content})}\n\n"
                    elif msg_type == "title_update":
                        yield f"data: {json.dumps({'title_update': content})}\n\n"
                except queue.Empty:
                    yield ": keepalive ping\n\n"
                    
        except GeneratorExit:
            if chat_id:
                active_streams[chat_id] = False
            return
                
        except Exception as e:
            yield f"data: {json.dumps({'error': f'An unknown error occurred: {str(e)}'})}\n\n"            
        finally:
            if not thread_started:
                cleanup_files(files_to_cleanup)
                is_system_busy = False
                active_chat_id = None
                active_generation_profile_id = None
                if chat_id:
                    active_streams.pop(chat_id, None)
                    task_queues.pop(chat_id, None)
            reset_active_profile(stream_profile_token)

        yield "data: [DONE]\n\n"

    return Response(stream_with_context(stream_generator()), mimetype='text/event-stream')