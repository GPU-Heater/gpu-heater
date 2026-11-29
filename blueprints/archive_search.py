import json
import urllib.error
import urllib.request
from langdetect import LangDetectException, detect
from blueprints.config import ZIM_READER_URL
from blueprints.database import get_setting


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

    response = _fetch_json(
        f"{base_url}/api/agent-search",
        payload={"prompt": prompt, "target_lang": target_lang},
        timeout=900,
    )
    answer = response.get("answer", "")
    if not isinstance(answer, str):
        answer = str(answer)
    return answer.strip(), target_lang
