import re
from pathlib import Path
from werkzeug.utils import secure_filename

ALLOWED_EXTENSIONS = {"csv"}
SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_\-]{1,100}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def is_allowed_csv(filename: str) -> bool:
    if not filename or "." not in filename:
        return False
    return filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def sanitize_csv_filename(filename: str) -> str:
    cleaned = secure_filename(filename)
    if not cleaned or not is_allowed_csv(cleaned):
        raise ValueError("Only valid .csv files are permitted.")
    return cleaned


def normalize_asset_name(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]+", "_", (raw or "").strip().lower()).strip("_")
    if not cleaned or len(cleaned) < 2:
        raise ValueError("Dataset name must contain at least 2 alphanumeric characters.")
    return cleaned[:100]


def validate_email(email: str) -> bool:
    return bool(email and EMAIL_RE.match(email.strip()))


def validate_positive_int(value, field_name: str, minimum: int = 0) -> int:
    try:
        num = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field_name} must be a valid integer.")
    if num < minimum:
        raise ValueError(f"{field_name} must be at least {minimum}.")
    return num


def safe_resolve_within(base_dir: str, file_path: str) -> Path:
    base = Path(base_dir).resolve()
    target = Path(file_path).resolve()
    if base not in target.parents and target != base:
        raise ValueError("Invalid file path outside allowed storage directory.")
    return target
