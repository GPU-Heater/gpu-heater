import difflib
import hashlib
import queue
import re
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import feedparser
import requests
from bs4 import BeautifulSoup

from blueprints.database import connect_db, init_db, get_setting, set_setting
from blueprints.profile_manager import get_profiles, use_profile, get_active_profile_id

DEFAULT_INTERVAL_MINUTES = 30
MIN_INTERVAL_MINUTES = 1
MAX_INTERVAL_MINUTES = 10080
RETENTION_DAYS = 365
FEED_TIMEOUT = (10, 20)
SCHEDULER_TICK_SECONDS = 30
IDLE_POLL_SECONDS = 3
DEFAULT_PROFILE_ID = "default"
SUMMARY_MAX_CHARS = 2000
ARTICLE_MAX_CHARS = 6000
ENRICH_CACHE_TTL = 6 * 3600
ENRICH_CACHE_LIMIT = 256
TITLE_MATCH_RATIO = 0.6
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
TRACKING_PARAMS = ("utm_", "fbclid", "gclid", "mc_cid", "mc_eid")

_write_queue = queue.Queue()
_pending_keys = set()
_pending_lock = threading.Lock()
_ingest_cond = threading.Condition()
_user_ingest_count = 0
_wake_event = threading.Event()
_force_profiles = set()
_force_lock = threading.Lock()
_last_scan = {"value": None}
_scan_lock = threading.Lock()
_busy_checker = {"fn": lambda: False}
_enrich_cache = {}
_enrich_lock = threading.Lock()
_started = False
_start_lock = threading.Lock()


@contextmanager
def user_ingest():
    global _user_ingest_count
    with _ingest_cond:
        _user_ingest_count += 1
    try:
        yield
    finally:
        with _ingest_cond:
            _user_ingest_count -= 1
            _ingest_cond.notify_all()


def _wait_for_user_ingest():
    with _ingest_cond:
        while _user_ingest_count > 0:
            _ingest_cond.wait()


def set_busy_checker(fn):
    _busy_checker["fn"] = fn


def is_system_busy():
    try:
        return bool(_busy_checker["fn"]())
    except Exception:
        return False


def get_scan_interval_minutes():
    with use_profile(DEFAULT_PROFILE_ID):
        try:
            interval = int(get_setting("rss_interval_minutes") or DEFAULT_INTERVAL_MINUTES)
        except (TypeError, ValueError):
            interval = DEFAULT_INTERVAL_MINUTES
    return max(MIN_INTERVAL_MINUTES, min(MAX_INTERVAL_MINUTES, interval))


def can_edit_interval():
    return get_active_profile_id() == DEFAULT_PROFILE_ID


def get_rss_settings():
    cleanup = str(get_setting("rss_cleanup_enabled")).lower() == "true"
    return {
        "interval_minutes": get_scan_interval_minutes(),
        "interval_editable": can_edit_interval(),
        "cleanup_enabled": cleanup,
    }


def save_rss_settings(interval_minutes=None, cleanup_enabled=None):
    if interval_minutes is not None:
        interval = int(interval_minutes)
        if interval != get_scan_interval_minutes():
            if not can_edit_interval():
                raise PermissionError("The scan interval can only be changed from the default profile.")
            if interval < MIN_INTERVAL_MINUTES or interval > MAX_INTERVAL_MINUTES:
                raise ValueError(f"Interval must be between {MIN_INTERVAL_MINUTES} and {MAX_INTERVAL_MINUTES} minutes.")
            set_setting("rss_interval_minutes", str(interval))
    if cleanup_enabled is not None:
        set_setting("rss_cleanup_enabled", "true" if cleanup_enabled else "false")
    _wake_event.set()
    return get_rss_settings()


def get_last_scan():
    with _scan_lock:
        ts = _last_scan["value"]
    return datetime.fromtimestamp(ts).isoformat(sep=" ", timespec="seconds") if ts else None


def request_scan(profile_id=None):
    with _force_lock:
        _force_profiles.add(profile_id or get_active_profile_id())
    _wake_event.set()


def is_valid_feed_url(url):
    try:
        parsed = urllib.parse.urlparse(str(url or "").strip())
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def normalize_link(link):
    link = str(link or "").strip()
    if not link:
        return ""
    try:
        parsed = urllib.parse.urlparse(link)
    except ValueError:
        return link
    query = [
        (k, v) for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if not k.lower().startswith(TRACKING_PARAMS)
    ]
    path = parsed.path.rstrip("/") or "/"
    return urllib.parse.urlunparse((
        parsed.scheme.lower(), parsed.netloc.lower(), path, parsed.params,
        urllib.parse.urlencode(query), "",
    ))


def _host(url):
    try:
        host = urllib.parse.urlparse(url).netloc.lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _clean_text(value, limit):
    if not value:
        return ""
    text = BeautifulSoup(str(value), "html.parser").get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _entry_datetime(entry):
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        value = entry.get(key)
        if value:
            try:
                return datetime(*value[:6], tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
            except (TypeError, ValueError):
                continue
    return None


def _ts(value):
    return value.isoformat(sep=" ", timespec="seconds") if value else None


def _entry_keys(entry, link, title):
    keys = []
    normalized = normalize_link(link)
    if normalized:
        keys.append("link:" + normalized)
    guid = str(entry.get("id") or "").strip()
    if guid:
        keys.append("guid:" + guid)
    clean_title = re.sub(r"\s+", " ", title.lower()).strip()
    if clean_title:
        digest = hashlib.sha1(f"{clean_title}|{_host(link)}".encode("utf-8")).hexdigest()
        keys.append("hash:" + digest)
    return keys


def _is_known(conn, keys, link):
    for key in keys:
        if conn.execute("SELECT 1 FROM processed_rss_links WHERE link = ?", (key,)).fetchone():
            return True
    return conn.execute(
        "SELECT 1 FROM rss_archive WHERE link = ? OR link = ?", (link, normalize_link(link))
    ).fetchone() is not None


def fetch_feed(url):
    response = requests.get(
        url, timeout=FEED_TIMEOUT,
        headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.8"},
    )
    response.raise_for_status()
    parsed = feedparser.parse(response.content, response_headers={"content-type": response.headers.get("Content-Type", "")})
    if not parsed.entries:
        if parsed.get("bozo"):
            raise ValueError(f"Invalid feed: {parsed.get('bozo_exception')}")
        return []
    return parsed.entries


def cleanup_old_items(profile_id=None):
    from blueprints.knowledge_base import delete_document_by_source
    cutoff = _ts(datetime.now() - timedelta(days=RETENTION_DAYS))
    conn = connect_db()
    try:
        rows = conn.execute(
            "SELECT id, link FROM rss_archive WHERE COALESCE(published_at, added_at) < ?", (cutoff,)
        ).fetchall()
        for item_id, link in rows:
            try:
                delete_document_by_source(f"RSS_{link}")
            except Exception as exc:
                print(f"RSS cleanup warning ({link}): {exc}")
            conn.execute("DELETE FROM rss_archive WHERE id = ?", (item_id,))
        conn.commit()
        if rows:
            print(f"RSS cleanup removed {len(rows)} items for profile {profile_id or get_active_profile_id()}.")
        return len(rows)
    finally:
        conn.close()


class ScanInterrupted(Exception):
    pass


def scan_profile(profile_id):
    cleanup_enabled = str(get_setting("rss_cleanup_enabled")).lower() == "true"
    cutoff = datetime.now() - timedelta(days=RETENTION_DAYS) if cleanup_enabled else None
    if cleanup_enabled:
        try:
            cleanup_old_items(profile_id)
        except Exception as exc:
            print(f"RSS cleanup error for profile {profile_id}: {exc}")

    conn = connect_db()
    try:
        feeds = conn.execute("SELECT id, url FROM rss_feeds").fetchall()
        queued = 0
        for feed_id, feed_url in feeds:
            if is_system_busy():
                raise ScanInterrupted()
            try:
                entries = fetch_feed(feed_url)
            except Exception as exc:
                print(f"RSS fetch error ({feed_url}): {exc}")
                continue
            for entry in entries:
                link = str(entry.get("link") or "").strip()
                if not is_valid_feed_url(link):
                    continue
                title = _clean_text(entry.get("title"), 500)
                published = _entry_datetime(entry)
                if cutoff and published and published < cutoff:
                    continue
                keys = _entry_keys(entry, link, title)
                pending_ids = {(profile_id, k) for k in keys}
                with _pending_lock:
                    if pending_ids & _pending_keys:
                        continue
                    if _is_known(conn, keys, link):
                        continue
                    _pending_keys.update(pending_ids)
                summary = entry.get("summary") or ""
                if not summary and entry.get("content"):
                    summary = entry["content"][0].get("value", "")
                _write_queue.put({
                    "profile_id": profile_id,
                    "keys": keys,
                    "title": title,
                    "link": link,
                    "summary": _clean_text(summary, SUMMARY_MAX_CHARS),
                    "published_at": published,
                    "source": _host(link),
                })
                queued += 1
        if queued:
            print(f"RSS scan queued {queued} new items for profile {profile_id}.")
    finally:
        conn.close()


def _format_document(item):
    lines = ["RSS", f"Title: {item['title']}", f"Link: {item['link']}"]
    if item.get("published_at"):
        lines.append(f"Published: {_ts(item['published_at'])}")
    if item.get("summary"):
        lines.append(f"Summary: {item['summary']}")
    return "\n".join(lines)


def _store_item(item):
    from blueprints.knowledge_base import add_document_to_db
    with use_profile(item["profile_id"]):
        conn = connect_db()
        try:
            if _is_known(conn, item["keys"], item["link"]):
                return
            if not add_document_to_db(_format_document(item), f"RSS_{item['link']}"):
                print(f"RSS item not stored, will retry on next scan: {item['link']}")
                return
            conn.execute(
                "INSERT INTO rss_archive (title, link, summary, source, added_at, published_at) VALUES (?, ?, ?, ?, ?, ?)",
                (item["title"], item["link"], item["summary"], item["source"], _ts(datetime.now()), _ts(item.get("published_at"))),
            )
            conn.executemany(
                "INSERT OR IGNORE INTO processed_rss_links (link) VALUES (?)", [(k,) for k in item["keys"]]
            )
            conn.commit()
        finally:
            conn.close()


def _wait_until_idle():
    while True:
        _wait_for_user_ingest()
        if not is_system_busy():
            return
        time.sleep(IDLE_POLL_SECONDS)


def _writer_loop():
    while True:
        item = _write_queue.get()
        try:
            _wait_until_idle()
            _store_item(item)
        except Exception as exc:
            print(f"RSS store error ({item.get('link')}): {exc}")
        finally:
            with _pending_lock:
                for key in item["keys"]:
                    _pending_keys.discard((item["profile_id"], key))
            _write_queue.task_done()


def _scan_profiles(profile_ids):
    for profile_id in profile_ids:
        if is_system_busy():
            raise ScanInterrupted()
        try:
            with use_profile(profile_id):
                init_db()
                scan_profile(profile_id)
        except ScanInterrupted:
            raise
        except Exception as exc:
            print(f"RSS worker error for profile {profile_id}: {exc}")


def _scheduler_loop():
    while True:
        waiting_for_idle = False
        try:
            with _force_lock:
                forced = set(_force_profiles)
            with _scan_lock:
                last = _last_scan["value"]
            interval = get_scan_interval_minutes() * 60
            due = last is None or time.time() - last >= interval
            if due or forced:
                if is_system_busy():
                    waiting_for_idle = True
                else:
                    if due:
                        profile_ids = [p.get("id", DEFAULT_PROFILE_ID) for p in get_profiles()]
                    else:
                        known = {p.get("id", DEFAULT_PROFILE_ID) for p in get_profiles()}
                        profile_ids = [pid for pid in forced if pid in known]
                    try:
                        _scan_profiles(profile_ids)
                        with _force_lock:
                            _force_profiles.difference_update(forced)
                        if due:
                            with _scan_lock:
                                _last_scan["value"] = time.time()
                    except ScanInterrupted:
                        waiting_for_idle = True
        except Exception as exc:
            print(f"RSS scheduler error: {exc}")
        _wake_event.wait(IDLE_POLL_SECONDS if waiting_for_idle else SCHEDULER_TICK_SECONDS)
        _wake_event.clear()


def start_rss_service():
    global _started
    with _start_lock:
        if _started:
            return
        _started = True
    threading.Thread(target=_writer_loop, name="rss-writer", daemon=True).start()
    threading.Thread(target=_scheduler_loop, name="rss-scheduler", daemon=True).start()


def _search_title(title):
    from ddgs import DDGS
    try:
        return list(DDGS().text(title, max_results=5)) or []
    except Exception as exc:
        print(f"RSS title search error: {exc}")
        return []


def _resolve_article_url(title, link):
    results = _search_title(title)
    if not results:
        return None
    target = normalize_link(link)
    host = _host(link)
    for result in results:
        if normalize_link(result.get("href")) == target:
            return result.get("href")
    for result in results:
        if host and _host(result.get("href", "")) == host:
            return result.get("href")
    lowered = title.lower()
    for result in results:
        candidate = str(result.get("title") or "").lower()
        if lowered in candidate or difflib.SequenceMatcher(None, lowered, candidate).ratio() >= TITLE_MATCH_RATIO:
            return link
    return None


def _cached_article(cache_key):
    with _enrich_lock:
        cached = _enrich_cache.get(cache_key)
        if cached and time.time() - cached[0] < ENRICH_CACHE_TTL:
            return cached[1], cached[2], True
    return None, None, False


def _cache_article(cache_key, url, content):
    with _enrich_lock:
        if len(_enrich_cache) >= ENRICH_CACHE_LIMIT:
            oldest = min(_enrich_cache, key=lambda k: _enrich_cache[k][0])
            _enrich_cache.pop(oldest, None)
        _enrich_cache[cache_key] = (time.time(), url, content)


def _load_archive_item(link):
    conn = connect_db()
    try:
        row = conn.execute(
            "SELECT title, summary, published_at, added_at FROM rss_archive WHERE link = ? ORDER BY id DESC LIMIT 1", (link,)
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return {"title": row[0] or "", "summary": row[1] or "", "published_at": row[2] or row[3] or ""}


def _enrich_rss(link, fallback_document, web_search):
    from blueprints.utils import scrape_webpage_content
    item = _load_archive_item(link)
    if item is None:
        match = re.search(r"^Title:\s*(.+)$", fallback_document or "", re.MULTILINE)
        item = {"title": match.group(1).strip() if match else "", "summary": "", "published_at": ""}
    header = [f"[RSS News] {item['title']}", f"Link: {link}"]
    if item["published_at"]:
        header.append(f"Published: {item['published_at']}")
    if item["summary"]:
        header.append(f"Summary: {item['summary']}")

    cache_key = (link, bool(web_search))
    url, content, hit = _cached_article(cache_key)
    if not hit:
        if web_search:
            url = _resolve_article_url(item["title"], link) if item["title"] else None
        else:
            url = link
        content = None
        if url:
            scraped = scrape_webpage_content(url, max_chars=ARTICLE_MAX_CHARS)
            if scraped and not scraped.startswith("["):
                content = scraped
        _cache_article(cache_key, url, content)

    if content:
        source_note = "verified via web search" if web_search else "from the RSS link"
        header.append(f"Article content ({source_note}, {url}):\n{content}")
    elif web_search and not url:
        header.append("Note: The headline could not be found by web search; only the RSS summary is available.")
    else:
        header.append("Note: The article page could not be read; only the RSS summary is available.")
    return "\n".join(header)


def build_news_context(entries, web_search=False):
    links = []
    fallback = {}
    for entry in entries:
        source = entry.get("source") or ""
        if not source.startswith("RSS_"):
            continue
        link = source[4:]
        if link not in fallback:
            links.append(link)
            fallback[link] = entry.get("document", "")
    if not links:
        return ""
    profile_id = get_active_profile_id()

    def run(link):
        with use_profile(profile_id):
            try:
                return _enrich_rss(link, fallback[link], web_search)
            except Exception as exc:
                print(f"RSS enrichment error ({link}): {exc}")
                return fallback[link]

    with ThreadPoolExecutor(max_workers=min(3, len(links))) as pool:
        blocks = list(pool.map(run, links))
    return "\n\n".join(block for block in blocks if block)
