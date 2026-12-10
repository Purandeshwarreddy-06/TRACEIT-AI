"""Security, validation, sanitization, and state-guard utilities for TRACEIT AI."""

from datetime import datetime
import re
from typing import Any, Dict, Optional, Tuple
import uuid

from config import ALLOWED_CATEGORIES, ALLOWED_IMAGE_MIMES, MAX_IMAGE_SIZE_BYTES


class ValidationError(ValueError):
    """Raised when user input or uploaded media fails security validation."""


_TAG_RE = re.compile(r"<[^>]*>")
_DANGEROUS_URI_RE = re.compile(r"(?i)\b(?:javascript|vbscript|data)\s*:")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

VALID_REPORT_TYPES = ("lost", "found")
VALID_CASE_STATUSES = ("pending", "verification_requested", "verified", "recovered")

# Strict allowed transitions; users can never jump directly to verified/recovered.
ALLOWED_CASE_TRANSITIONS = {
    "pending": {"verification_requested"},
    "verification_requested": {"verified", "pending"},
    "verified": {"recovered"},
    "recovered": set(),
}


def sanitize_plain_text(
    value: Any,
    field_name: str,
    max_length: int = 500,
    required: bool = True,
    allow_newlines: bool = False,
) -> str:
    """Validate and sanitize plain text against HTML/script injection."""
    if value is None:
        if required:
            raise ValidationError(f"{field_name} is required.")
        return ""

    if not isinstance(value, str):
        raise ValidationError(f"{field_name} must be a text string.")

    cleaned = _CONTROL_RE.sub("", value)
    if not allow_newlines:
        cleaned = cleaned.replace("\r", " ").replace("\n", " ")
    else:
        cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")

    # Strip any HTML tags and stray angle brackets to prevent HTML injection.
    cleaned = _TAG_RE.sub("", cleaned)
    cleaned = cleaned.replace("<", "").replace(">", "")
    cleaned = _DANGEROUS_URI_RE.sub("", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()

    if required and not cleaned:
        raise ValidationError(f"{field_name} cannot be empty.")

    if len(cleaned) > max_length:
        raise ValidationError(
            f"{field_name} exceeds maximum length of {max_length} characters."
        )

    return cleaned


def validate_category(value: Any) -> str:
    """Validate item category against the allowlist."""
    cat = sanitize_plain_text(value, "Category", max_length=60, required=True)
    if cat not in ALLOWED_CATEGORIES:
        raise ValidationError(
            f"Invalid category '{cat}'. Must be one of: {', '.join(ALLOWED_CATEGORIES)}."
        )
    return cat


def validate_report_type(value: Any) -> str:
    """Validate report type ('lost' or 'found')."""
    rtype = sanitize_plain_text(value, "Report type", max_length=20, required=True).lower()
    if rtype not in VALID_REPORT_TYPES:
        raise ValidationError("Report type must be 'lost' or 'found'.")
    return rtype


def validate_datetime_str(value: Any, field_name: str = "Date and time") -> str:
    """Validate and normalize an ISO-like date/time string."""
    raw = sanitize_plain_text(value, field_name, max_length=40, required=True)
    normalized = raw.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValidationError(
            f"{field_name} must be a valid ISO date/time (e.g., 2026-12-10T09:30)."
        ) from exc
    return dt.replace(microsecond=0).isoformat()


def detect_image_format(data: bytes) -> Optional[Tuple[str, str]]:
    """Inspect magic bytes to verify genuine image format (JPEG, PNG, GIF, WEBP)."""
    if len(data) < 12:
        return None
    if data.startswith(b"\xff\xd8\xff"):
        return ("image/jpeg", "jpg")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ("image/png", "png")
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return ("image/gif", "gif")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ("image/webp", "webp")
    return None


def validate_image_bytes(
    data: bytes,
    declared_mime: Optional[str] = None,
    max_size_bytes: int = MAX_IMAGE_SIZE_BYTES,
) -> Tuple[str, str, str]:
    """Validate uploaded image bytes, MIME type, size <= 1 MB, and generate safe filename.

    Returns:
        (canonical_mime, extension, safe_random_filename)
    """
    if not data:
        raise ValidationError("Uploaded image file is empty.")

    if len(data) > max_size_bytes:
        raise ValidationError(
            f"Image exceeds maximum allowed size of {max_size_bytes // (1024 * 1024)} MB "
            f"({max_size_bytes} bytes)."
        )

    detected = detect_image_format(data)
    if not detected:
        raise ValidationError(
            "Unsupported or invalid image file. Only JPEG, PNG, WEBP, and GIF images are allowed."
        )

    canonical_mime, ext = detected

    if declared_mime:
        normalized_mime = declared_mime.split(";")[0].strip().lower()
        if normalized_mime not in ALLOWED_IMAGE_MIMES:
            raise ValidationError(
                f"MIME type '{normalized_mime}' is not allowed. "
                "Allowed types: image/jpeg, image/png, image/webp, image/gif."
            )
        declared_ext = ALLOWED_IMAGE_MIMES[normalized_mime]
        if declared_ext != ext:
            raise ValidationError(
                "Declared image MIME type does not match the actual file content."
            )

    safe_filename = f"{uuid.uuid4().hex}.{ext}"
    return canonical_mime, ext, safe_filename


def validate_safe_image_filename(filename: str) -> str:
    """Validate stored image filename strictly matches <32hex>.<ext>."""
    if not isinstance(filename, str) or not re.fullmatch(
        r"[0-9a-f]{32}\.(?:jpg|png|webp|gif)", filename
    ):
        raise ValidationError("Invalid image identifier.")
    return filename


def sanitize_report_public(report: Dict[str, Any]) -> Dict[str, Any]:
    """Strip private ownership clues and any private contact fields from a report."""
    private_keys = {
        "private_clue",
        "private_clue_present",
        "owner_contact",
        "contact",
        "email",
        "phone",
    }
    public = {k: v for k, v in report.items() if k not in private_keys}
    public["has_private_clue"] = bool(report.get("private_clue"))
    return public


def validate_case_transition(current_status: str, target_status: str) -> None:
    """Ensure recovery case status transitions follow server-enforced workflow."""
    if target_status not in VALID_CASE_STATUSES:
        raise ValidationError(f"Invalid target status '{target_status}'.")
    allowed = ALLOWED_CASE_TRANSITIONS.get(current_status, set())
    if target_status not in allowed:
        raise ValidationError(
            f"Cannot transition case status directly from '{current_status}' to '{target_status}'."
        )
