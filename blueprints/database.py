import json
import sqlite3
from blueprints.config import get_db_path, ZIM_READER_URL

DEFAULT_HISTORY_LIMIT = 10

DEFAULT_CHAT_OPTIONS = {
    "webSearch": False,
    "archiveSearch": False,
    "useKnowledgeBase": False,
    "useNews": False,
    "useContext": False,
    "autoLearn": False,
    "unlimitedToken": False,
    "bypassEnhancing": False,
}


def connect_db():
    conn = sqlite3.connect(get_db_path(), timeout=30)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = connect_db()
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, created_at TIMESTAMP, is_pinned INTEGER DEFAULT 0)''')
    c.execute('''CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, role TEXT, content TEXT, timestamp TIMESTAMP, FOREIGN KEY(chat_id) REFERENCES chats(id))''')
    c.execute('''CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS rss_feeds (id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT UNIQUE, added_at TIMESTAMP)''')
    c.execute('''CREATE TABLE IF NOT EXISTS processed_rss_links (link TEXT PRIMARY KEY)''')
    c.execute('''CREATE TABLE IF NOT EXISTS rss_archive (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, link TEXT, summary TEXT, source TEXT, added_at TIMESTAMP, published_at TIMESTAMP)''')
    rss_columns = {row[1] for row in c.execute("PRAGMA table_info(rss_archive)").fetchall()}
    if "published_at" not in rss_columns:
        c.execute("ALTER TABLE rss_archive ADD COLUMN published_at TIMESTAMP")
    message_columns = {row[1] for row in c.execute("PRAGMA table_info(messages)").fetchall()}
    for column in ("context_tokens", "context_size"):
        if column not in message_columns:
            try:
                c.execute(f"ALTER TABLE messages ADD COLUMN {column} INTEGER")
            except sqlite3.OperationalError as exc:
                if "duplicate column" not in str(exc).lower():
                    raise
    c.execute("CREATE INDEX IF NOT EXISTS idx_rss_archive_link ON rss_archive(link)")

    default_settings = {
        "workspace_path": "",
        "personal_context": "",
        "system_prompt": "You are a helpful assistant. Format your responses in Markdown. Always detect the user's language and respond entirely in the same language as the user's input. Do NOT generate algorithms, workflows, or Mermaid diagrams by default. Only generate and illustrate algorithms, processes, or step-by-step logic using Mermaid.js diagrams (mermaid ... ) when the user explicitly requests a diagram, flowchart, algorithm, or visual workflow.",
        "tts_voice": "",
        "timeout_enabled": "false",
        "timeout_sec": "300",
        "default_model": "qwen3.8:27b",
        "model_unload_timeout": "5",
        "context_length": "0",
        "history_limit_enabled": "true",
        "history_limit": str(DEFAULT_HISTORY_LIMIT),
        "archive_reader_url": ZIM_READER_URL,
        "chat_options": json.dumps(DEFAULT_CHAT_OPTIONS),
        "rss_interval_minutes": "30",
        "rss_cleanup_enabled": "false",
    }
    for k, v in default_settings.items():
        c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

    conn.commit()
    conn.close()


def get_setting(key):
    conn = connect_db()
    c = conn.cursor()
    c.execute("SELECT value FROM settings WHERE key = ?", (key,))
    res = c.fetchone()
    conn.close()
    if res:
        return res[0]
    if key == "archive_reader_url":
        return ZIM_READER_URL
    return ""


def set_setting(key, value):
    conn = connect_db()
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
    conn.commit()
    conn.close()


def normalize_history_limit(value):
    try:
        limit = int(str(value).strip())
    except (TypeError, ValueError):
        return DEFAULT_HISTORY_LIMIT
    return limit if 0 < limit <= 1000000 else DEFAULT_HISTORY_LIMIT


def get_history_limit():
    if get_setting("history_limit_enabled") == "false":
        return -1
    return normalize_history_limit(get_setting("history_limit"))


def get_chat_options():
    raw_value = get_setting("chat_options")
    try:
        stored = json.loads(raw_value) if raw_value else {}
    except (TypeError, ValueError):
        stored = {}

    options = dict(DEFAULT_CHAT_OPTIONS)
    if isinstance(stored, dict):
        for key in options:
            if key in stored:
                options[key] = stored[key] is True or str(stored[key]).lower() == "true"
    return options


def set_chat_options(values):
    options = get_chat_options()
    if isinstance(values, dict):
        for key in options:
            if key in values:
                value = values[key]
                options[key] = value is True or str(value).lower() == "true"
    set_setting("chat_options", json.dumps(options, ensure_ascii=False))
    return options
