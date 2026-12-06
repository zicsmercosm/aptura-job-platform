"""Upload validation for assessment reference documents and candidate deliverables: extension allowlist, size limit
and a content check (magic bytes, or valid UTF-8 text), so a renamed executable or HTML page is refused."""
import hashlib
import uuid
import zipfile
from io import BytesIO

from app.core.config import get_settings
from app.core.errors import DomainError
from app.modules.assessments.schemas import DELIVERABLE_TYPES

CONTENT_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "zip": "application/zip",
    "csv": "text/csv", "txt": "text/plain", "md": "text/markdown", "json": "application/json",
    "py": "text/x-python", "ipynb": "application/x-ipynb+json",
    "png": "image/png", "jpg": "image/jpeg",
}
TEXT = {"csv", "txt", "md", "json", "py", "ipynb"}
OOXML = {"docx": "word/", "xlsx": "xl/", "pptx": "ppt/"}


def extension(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return "jpg" if ext == "jpeg" else ext


def check_upload(filename: str, data: bytes, allowed: list[str] | None = None) -> tuple[str, str]:
    """Returns (content_type, sha256). Raises a 4xx DomainError describing what is accepted."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    if not data:
        raise DomainError("empty_file", "The file is empty", 422)
    if len(data) > limit:
        raise DomainError("file_too_large", f"Files must be under {get_settings().max_upload_mb} MB", 413)
    ext = extension(filename)
    permitted = [t for t in (allowed or DELIVERABLE_TYPES)]
    if ext not in permitted:
        raise DomainError("file_type_not_allowed", f"Accepted file types: {', '.join(permitted)}", 415)
    ok = False
    if ext == "pdf":
        ok = data.startswith(b"%PDF-")
    elif ext == "png":
        ok = data.startswith(b"\x89PNG\r\n\x1a\n")
    elif ext == "jpg":
        ok = data.startswith(b"\xff\xd8\xff")
    elif ext in OOXML or ext == "zip":
        try:
            with zipfile.ZipFile(BytesIO(data)) as z:
                names = z.namelist()
            ok = ext == "zip" or any(n.startswith(OOXML[ext]) for n in names)
        except zipfile.BadZipFile:
            ok = False
    elif ext in TEXT:
        try:
            text = data.decode("utf-8")
            ok = "\x00" not in text and not text.lstrip().lower().startswith(("<!doctype html", "<html", "<script"))
        except UnicodeDecodeError:
            ok = False
    if not ok:
        raise DomainError("file_content_mismatch", f"This file's content doesn't match a .{ext} file", 415)
    return CONTENT_TYPES[ext], hashlib.sha256(data).hexdigest()


def safe_filename(name: str) -> str:
    keep = "".join(c for c in (name or "file") if c.isalnum() or c in "._- ")[:120].strip()
    return keep or f"file-{uuid.uuid4().hex[:8]}"
