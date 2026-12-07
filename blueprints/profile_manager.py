import contextvars
import json
import os
import re
import shutil
import threading
import unicodedata
import uuid
from contextlib import contextmanager
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER_ROOT = os.path.join(BASE_DIR, "user")
PROFILE_DATA_ROOT = os.path.join(USER_ROOT, "profiles")
PROFILE_INDEX = os.path.join(USER_ROOT, "profiles.json")
_ACTIVE_PROFILE = contextvars.ContextVar("heater_active_profile", default="default")
_LAYOUT_LOCK = threading.RLock()
_RESERVED_ROOT_ENTRIES = {"profiles", "profiles.json", "logs"}


def _safe_profile_id(value):
    value = str(value or "default").strip()
    if value == "default":
        return value
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", value):
        return "default"
    return value


def _ensure_profile_layout():
    with _LAYOUT_LOCK:
        os.makedirs(USER_ROOT, exist_ok=True)
        os.makedirs(PROFILE_DATA_ROOT, exist_ok=True)
        default_dir = os.path.join(PROFILE_DATA_ROOT, "default")
        os.makedirs(default_dir, exist_ok=True)

        migration_marker = os.path.join(default_dir, ".legacy_user_root_migrated")
        if os.path.exists(migration_marker):
            return

        backup_dir = os.path.join(default_dir, "legacy_root_backup")
        migration_errors = []
        for entry in os.listdir(USER_ROOT):
            if entry in _RESERVED_ROOT_ENTRIES:
                continue

            source = os.path.join(USER_ROOT, entry)
            destination = os.path.join(default_dir, entry)
            try:
                if os.path.lexists(destination):
                    os.makedirs(backup_dir, exist_ok=True)
                    backup_target = os.path.join(backup_dir, entry)
                    if os.path.lexists(backup_target):
                        suffix = uuid.uuid4().hex[:8]
                        backup_target = os.path.join(backup_dir, f"{entry}.{suffix}")
                    shutil.move(source, backup_target)
                else:
                    shutil.move(source, destination)
            except Exception as exc:
                migration_errors.append(f"{entry}: {exc}")

        if not migration_errors:
            with open(migration_marker, "w", encoding="utf-8") as marker_file:
                marker_file.write("Legacy user-root data migration completed.\n")
        else:
            print("Profile migration warnings: " + "; ".join(migration_errors))


def set_active_profile(profile_id):
    return _ACTIVE_PROFILE.set(_safe_profile_id(profile_id))


def reset_active_profile(token):
    if token is not None:
        try:
            _ACTIVE_PROFILE.reset(token)
        except (ValueError, RuntimeError):
            pass


def get_active_profile_id():
    return _ACTIVE_PROFILE.get()


def get_profiles():
    _ensure_profile_layout()

    if not os.path.isfile(PROFILE_INDEX):
        profiles = [
            {
                "id": "default",
                "name": "Default",
                "created_at": None
            }
        ]
        _write_profiles(profiles)
        return profiles

    try:
        with open(PROFILE_INDEX, "r", encoding="utf-8") as file:
            profiles = json.load(file)

        if not isinstance(profiles, list):
            raise ValueError("Invalid profiles index")

        valid_profiles = []
        seen_ids = set()

        for item in profiles:
            if not isinstance(item, dict):
                continue

            profile_id = item.get("id")

            if (
                not isinstance(profile_id, str)
                or _safe_profile_id(profile_id) != profile_id
                or profile_id in seen_ids
            ):
                continue

            seen_ids.add(profile_id)
            valid_profiles.append(item)

        profiles = valid_profiles

    except (json.JSONDecodeError, OSError, ValueError) as exc:
        print(f"Profile index read error: {exc}")

        return [
            {
                "id": "default",
                "name": "Default",
                "created_at": None
            }
        ]

    if not any(item.get("id") == "default" for item in profiles):
        profiles.insert(
            0,
            {
                "id": "default",
                "name": "Default",
                "created_at": None
            }
        )

    for item in profiles:
        os.makedirs(
            os.path.join(PROFILE_DATA_ROOT, item["id"]),
            exist_ok=True
        )

    return profiles

def _write_profiles(profiles):
    os.makedirs(USER_ROOT, exist_ok=True)

    with open(PROFILE_INDEX, "w", encoding="utf-8") as file:
        json.dump(
            profiles,
            file,
            ensure_ascii=False,
            indent=2
        )

def profile_exists(profile_id):
    raw_profile_id = str(profile_id or "default").strip()
    safe_profile_id = _safe_profile_id(raw_profile_id)
    if safe_profile_id != raw_profile_id:
        return False
    return any(item.get("id") == safe_profile_id for item in get_profiles())


def create_profile(name, password=None):
    name = str(name or "").strip()
    if not name:
        raise ValueError("Profile name must not empty.")
    if len(name) > 48:
        raise ValueError("Profile name must not exceed 48 characters.")

    normalized = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", normalized.lower()).strip("-_") or "profile"
    slug = slug[:40]
    profiles = get_profiles()
    existing_ids = {item.get("id") for item in profiles}
    profile_id = slug
    if profile_id == "default" or profile_id in existing_ids:
        profile_id = f"{slug}-{uuid.uuid4().hex[:6]}"

    profile_entry = {"id": profile_id, "name": name, "created_at": None}
    if password:
        password = str(password)
        if len(password) < 4:
            raise ValueError("Profile password must be at least 4 characters.")
        profile_entry["password_hash"] = generate_password_hash(password, method="pbkdf2:sha256")
    profiles.append(profile_entry)
    _write_profiles(profiles)
    os.makedirs(get_profile_dir(profile_id), exist_ok=True)
    return profile_id


def get_profile(profile_id):
    raw_profile_id = str(profile_id or "").strip()
    if not raw_profile_id or _safe_profile_id(raw_profile_id) != raw_profile_id:
        return None
    return next((item for item in get_profiles() if item.get("id") == raw_profile_id), None)


def get_profile_password_hash(profile_id):
    profile = get_profile(profile_id)
    return profile.get("password_hash") if profile else None


def verify_profile_password(profile_id, password):
    password_hash = get_profile_password_hash(profile_id)
    if not password_hash:
        return True
    try:
        return check_password_hash(password_hash, str(password or ""))
    except (TypeError, ValueError):
        return False


def set_profile_password(profile_id, password=None):
    raw_profile_id = str(profile_id or "").strip()
    if not raw_profile_id or _safe_profile_id(raw_profile_id) != raw_profile_id:
        raise ValueError("Profile not found.")
    with _LAYOUT_LOCK:
        profiles = get_profiles()
        profile = next((item for item in profiles if item.get("id") == raw_profile_id), None)
        if profile is None:
            raise ValueError("Profile not found.")
        if password:
            password = str(password)
            if len(password) < 4:
                raise ValueError("Profile password must be at least 4 characters.")
            profile["password_hash"] = generate_password_hash(password, method="pbkdf2:sha256")
        else:
            profile.pop("password_hash", None)
        _write_profiles(profiles)
    return bool(password)


def delete_profile(profile_id):
    raw_profile_id = str(profile_id or "").strip()
    if not raw_profile_id or _safe_profile_id(raw_profile_id) != raw_profile_id:
        raise ValueError("Profile not found.")
    if raw_profile_id == "default":
        raise ValueError("The default profile cannot be deleted.")

    with _LAYOUT_LOCK:
        profiles = get_profiles()
        if not any(item.get("id") == raw_profile_id for item in profiles):
            raise ValueError("Profile not found.")
        _write_profiles([item for item in profiles if item.get("id") != raw_profile_id])
        profile_path = os.path.join(PROFILE_DATA_ROOT, raw_profile_id)
        if os.path.isdir(profile_path):
            shutil.rmtree(profile_path, ignore_errors=False)
    return True


def get_profile_dir(profile_id=None):
    profile_id = _safe_profile_id(
        profile_id if profile_id is not None
        else get_active_profile_id()
    )
    return os.path.join(PROFILE_DATA_ROOT, profile_id)


def get_profile_path(*parts, profile_id=None):
    root = get_profile_dir(profile_id)
    path = os.path.join(root, *parts)
    parent = os.path.dirname(path) if os.path.splitext(path)[1] else path
    os.makedirs(parent, exist_ok=True)
    return path


@contextmanager
def use_profile(profile_id):
    token = set_active_profile(profile_id)
    try:
        yield
    finally:
        reset_active_profile(token)
