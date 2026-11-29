import os
from blueprints.profile_manager import get_profile_path, get_profile_dir

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_FILE_SIZE_MB = 100
COMFYUI_URL = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")
OLLAMA_TIMEOUT = None
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
ZIM_READER_URL = os.environ.get("ZIM_READER_URL", "http://127.0.0.1:5000").rstrip("/")

def get_db_path(): return get_profile_path("chat_history.db")
def get_upload_folder(): return get_profile_path("uploads")
def get_voices_folder(): return get_profile_path("voices")
def get_generated_audio_folder(): return get_profile_path("generated_audio")
def get_generated_docs_folder(): return get_profile_path("generated_docs")
def get_generated_media_folder(): return get_profile_path("generated_media")
def get_knowledge_db_path(): return get_profile_path("knowledge_db")

DEFAULT_PROFILE_DIR = get_profile_dir("default")
DB_NAME = os.path.join(DEFAULT_PROFILE_DIR, "chat_history.db")
UPLOAD_FOLDER = os.path.join(DEFAULT_PROFILE_DIR, "uploads")
VOICES_FOLDER = os.path.join(DEFAULT_PROFILE_DIR, "voices")
GENERATED_AUDIO_FOLDER = os.path.join(DEFAULT_PROFILE_DIR, "generated_audio")
GENERATED_DOCS_FOLDER = os.path.join(DEFAULT_PROFILE_DIR, "generated_docs")
GENERATED_MEDIA_FOLDER = os.path.join(DEFAULT_PROFILE_DIR, "generated_media")
for folder in [UPLOAD_FOLDER, VOICES_FOLDER, GENERATED_AUDIO_FOLDER, GENERATED_DOCS_FOLDER, GENERATED_MEDIA_FOLDER]:
    os.makedirs(folder, exist_ok=True)

VIDEO_EXTS = {'.mp4', '.avi', '.mov', '.mkv', '.webm'}
AUDIO_EXTS = {'.mp3', '.wav', '.m4a', '.ogg', '.flac'}
IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp'}
TEXT_EXTS  = {'.txt', '.json', '.csv', '.log', '.md', '.py', '.js', '.html', '.css', '.xml', '.yml', '.yaml', '.sh', '.bat', '.php', '.java', '.c', '.cpp', '.h', '.hpp', '.rs', '.go', '.swift', '.kt', '.kts', '.dart', '.ts', '.jsx', '.tsx', '.cs'}
DOC_EXTS   = {'.pdf', '.doc', '.docx', '.ppt', '.pptx', '.xls', '.xlsx'}
ARCHIVE_EXTS = {'.zip', '.tar', '.gz', '.tgz', '.tar.gz', '.rar'}
IGNORE_DIRS = ['.git', 'node_modules', 'venv', '__pycache__', 'lib', 'vendor', '.idea', '.vscode', '.next', 'dist', 'build']
DEFAULT_EXTS = [".html", ".css", ".js", ".ts", ".php", ".sql", ".xml", ".json", ".csv", ".md", ".yaml", ".yml", ".sh", ".bat", ".pl", ".ps1", ".c", ".cpp", ".h", ".hpp", ".m", ".mm", ".rs", ".dart", ".java", ".py", ".cs", ".rb", ".go", ".swift", ".kt", ".kts", ".jsx", ".tsx"]

EMBEDDING_FILE = os.path.join(BASE_DIR, "embedding_model.txt")
if os.path.exists(EMBEDDING_FILE):
    try:
        with open(EMBEDDING_FILE, "r", encoding="utf-8") as f:
            EMBEDDING_MODEL_NAME = f.read().strip() or "nomic-embed-text"
    except Exception:
        EMBEDDING_MODEL_NAME = "nomic-embed-text"
else:
    EMBEDDING_MODEL_NAME = "nomic-embed-text"
