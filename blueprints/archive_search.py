import base64
import hashlib
import html
import json
import os
import re
import urllib.error
import urllib.request
from langdetect import LangDetectException, detect
from blueprints.config import ZIM_READER_URL, get_generated_media_folder
from blueprints.database import get_setting
from blueprints.model_slot import use_model


def _reader_url():
    return (get_setting("archive_reader_url") or ZIM_READER_URL).strip().rstrip("/")


def _fetch_json(url, payload=None, timeout=900):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json; charset=utf-8"} if payload is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if payload is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8-sig"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"ZIM Reader HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"ZIM Reader connection error: {exc.reason}") from exc


def _detect_language(text):
    try:
        code = detect(text)
    except LangDetectException as exc:
        raise ValueError("The text's language could not be detected.") from exc
    if not code or not code.strip():
        raise ValueError("There was an error detecting the text's language.")
    return code.strip().lower()


def search_archive(prompt):
    answer, target_lang, _images = search_archive_with_images(prompt, include_images=False)
    return answer, target_lang


def search_archive_with_images(prompt, include_images=True):
    if not prompt or not prompt.strip():
        raise ValueError("Search prompt cannot be empty.")

    base_url = _reader_url()
    if not base_url:
        raise ValueError("ZIM Reader URL is not configured. Please set it in the settings.")

    target_lang = _detect_language(prompt)
    language_data = _fetch_json(f"{base_url}/api/languages", timeout=30)
    supported_codes = {str(code).lower() for code in (language_data.get("languages") or {}).keys()}
    supported_codes.add("en")
    if target_lang not in supported_codes:
        raise ValueError(f"Detected language '{target_lang}' is not supported by the ZIM Reader.")

    with use_model("ollama"):
        response = _fetch_json(
            f"{base_url}/api/agent-search",
            payload={"prompt": prompt, "target_lang": target_lang, "include_images": include_images},
            timeout=1800,
        )
    answer = response.get("answer", "")
    if not isinstance(answer, str):
        answer = str(answer)
    images = response.get("images") if include_images else []
    images = [image for image in images if isinstance(image, dict)] if isinstance(images, list) else []
    return answer.strip(), target_lang, images


ARCHIVE_ANSWER_RULES = (
    "Rules for using the archive results (they take precedence over the instruction to answer entirely in the user's language):\n"
    "- Reproduce code blocks from the archive exactly. Never translate keywords, identifiers, strings or output; "
    "only comments may be in the user's language.\n"
    "- Decide from the context which technical terms stay in English: keep those that experts writing in the user's "
    "language normally leave untranslated.\n"
    "- Decide the same way for anything in another foreign language: keep the original wording if it matters (terms, "
    "names, titles, words under discussion), otherwise translate it.\n"
    "- At the first mention only, add a short meaning in parentheses, in the user's language, to each kept term or "
    "foreign word. Keep the explanations that the archive results already contain.\n"
    "- Do not write image links yourself."
)

IMAGE_EXT_BY_TYPE = {
    "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif", "image/bmp": ".bmp",
}
MAX_ARCHIVE_IMAGE_BYTES = 25 * 1024 * 1024
ARCHIVE_MEDIA_START = "<!--archive-media-->"
ARCHIVE_MEDIA_END = "<!--/archive-media-->"

SOURCE_LABELS = {
    "en": {
        "source": "Source", "reference": "Reference image", "license": "License", "original": "original image",
        "per_file": "each Wikimedia file has its own license",
        "file_page": "look it up on the Commons file page",
        "unknown": "not stated in the archive",
    }
}


def save_archive_image(image):
    if image.get("data"):
        content_type = str(image.get("mimetype") or "")
        content = base64.b64decode(image["data"])
    else:
        relative_url = str(image.get("url") or "")
        if not relative_url.startswith("/zim/"):
            raise ValueError("The ZIM Reader returned an invalid image address.")
        with urllib.request.urlopen(_reader_url() + relative_url, timeout=300) as response:
            content_type = response.headers.get_content_type()
            content = response.read(MAX_ARCHIVE_IMAGE_BYTES + 1)
    extension = IMAGE_EXT_BY_TYPE.get(content_type)
    if not extension or not content or len(content) > MAX_ARCHIVE_IMAGE_BYTES:
        raise ValueError(f"The archive image cannot be used ({content_type}).")

    filename = f"archive_{hashlib.sha256(content).hexdigest()[:16]}{extension}"
    path = os.path.join(get_generated_media_folder(), filename)
    if not os.path.exists(path):
        with open(path, "wb") as output:
            output.write(content)
    return path, f"/generated_media/{filename}"


def _safe_text(value):
    text = " ".join(re.sub(r"[\[\]]", " ", str(value or "")).split())
    return re.sub(r"([\\`*_~|!()])", r"\\\1", html.escape(text, quote=False))


def _source_note(image, language, label_key="source"):
    labels = SOURCE_LABELS.get(language, SOURCE_LABELS["en"])
    source = f"{_safe_text(image.get('article_title'))} — {_safe_text(image.get('name'))}"
    if image.get("archive_title"):
        source += f" ({_safe_text(image['archive_title'])})"

    license_url = str(image.get("license_url") or "")
    if not re.fullmatch(r"https://[^\s()<>\"]+", license_url):
        license_url = ""
    if image.get("license_scope") == "per_file":
        license_text = labels["per_file"]
        if license_url:
            license_text += f", [{labels['file_page']}]({license_url})"
    elif image.get("license"):
        license_text = _safe_text(image["license"])
        if license_url:
            license_text = f"[{license_text}]({license_url})"
    else:
        license_text = labels["unknown"]
    return f"*{labels[label_key]}: {source} · {labels['license']}: {license_text}*"


def _wrap_media(body):
    return f"\n\n{ARCHIVE_MEDIA_START}\n\n{body}\n\n{ARCHIVE_MEDIA_END}\n"


def build_archive_images_block(images, language):
    parts, shown = [], []
    for image in images:
        try:
            _path, media_url = save_archive_image(image)
        except Exception as exc:
            print(f"Archive image could not be loaded: {exc}")
            continue
        shown.append(image)
        alt_text = _safe_text(image.get("name")).replace("\\", "")
        parts.append(f"![{alt_text}]({media_url})\n\n{_source_note(image, language)}")
    return (_wrap_media("\n\n".join(parts)) if parts else ""), shown


def build_archive_images_context(images):
    lines = [
        f"- {image.get('name')} (article: {image.get('article_title')}): {image.get('description')}"
        for image in images
    ]
    return (
        "\n\n[Archive Images]\nThese images are shown to the user below your answer. "
        "Refer to them where it helps:\n" + "\n".join(lines)
    ) if lines else ""


def strip_archive_media(text):
    return re.sub(
        re.escape(ARCHIVE_MEDIA_START) + r".*?" + re.escape(ARCHIVE_MEDIA_END), "", text, flags=re.DOTALL
    ).rstrip()


def find_reference_image(prompt, editing=False):
    base_url = _reader_url()
    if not base_url:
        raise ValueError("ZIM Reader URL is not configured. Please set it in the settings.")
    with use_model("ollama"):
        response = _fetch_json(f"{base_url}/api/image-search", payload={"prompt": prompt, "editing": editing}, timeout=900)
    image = response.get("image")
    if not isinstance(image, dict):
        return None
    path, media_url = save_archive_image(image)
    return {**image, "local_path": path, "media_url": media_url}


def build_reference_context(image, user_has_image=False):
    usage = (
        "It is only a visual reference for writing the prompt; the generation model receives the user's own image."
        if user_has_image
        else "It is sent to the generation model together with your prompt."
    )
    return (
        "\n\n[Reference Image From The Local Archive]\n"
        f"A reference image was found. {usage}\n"
        f"Image: {image.get('name')} (article: {image.get('article_title')})\n"
        f"Content: {image.get('description') or image.get('caption') or image.get('alt') or '-'}"
    )


def build_reference_note(image, prompt):
    try:
        language = _detect_language(prompt)
    except ValueError:
        language = "en"
    labels = SOURCE_LABELS.get(language, SOURCE_LABELS["en"])
    return _wrap_media(
        f"{_source_note(image, language, 'reference')} · [{labels['original']}]({image['media_url']})"
    )
