"""Application configuration for TRACEIT AI."""

import os
import secrets


ALLOWED_CATEGORIES = (
    "Electronics",
    "Wallets & IDs",
    "Keys",
    "Bags & Luggage",
    "Jewelry & Watches",
    "Documents",
    "Clothing",
    "Accessories",
    "Other",
)

MAX_IMAGE_SIZE_BYTES = 1 * 1024 * 1024  # 1 MB strict maximum

ALLOWED_IMAGE_MIMES = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}


def _load_secret_from_gcp(secret_resource_name: str) -> str:
    """Optionally fetch a secret from Google Secret Manager."""
    if not secret_resource_name:
        return ""
    try:
        from google.cloud import secretmanager  # type: ignore

        client = secretmanager.SecretManagerServiceClient()
        response = client.access_secret_version(request={"name": secret_resource_name})
        return response.payload.data.decode("utf-8").strip()
    except Exception:
        return ""


class Config:
    """Runtime configuration loaded from environment variables or Secret Manager."""

    def __init__(self) -> None:
        self.PORT = int(os.environ.get("PORT", "8080"))
        self.DEBUG = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
        self.TESTING = os.environ.get("TESTING", "false").lower() == "true"
        self.SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

        self.GCP_PROJECT = (
            os.environ.get("GOOGLE_CLOUD_PROJECT")
            or os.environ.get("GCP_PROJECT")
            or ""
        )
        self.GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        self.GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
        if not self.GEMINI_API_KEY:
            secret_name = os.environ.get("GEMINI_API_KEY_SECRET", "").strip()
            if secret_name:
                self.GEMINI_API_KEY = _load_secret_from_gcp(secret_name)

        self.GCS_BUCKET_NAME = os.environ.get("GCS_BUCKET_NAME", "").strip()
        self.FIRESTORE_COLLECTION_PREFIX = os.environ.get(
            "FIRESTORE_COLLECTION_PREFIX", "traceit_"
        )

        # DB_BACKEND: "firestore", "memory", or "auto"
        self.DB_BACKEND = os.environ.get("DB_BACKEND", "auto").lower()
        # STORAGE_BACKEND: "gcs", "local", or "auto"
        self.STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "auto").lower()
        self.LOCAL_UPLOAD_DIR = os.environ.get("LOCAL_UPLOAD_DIR", "")

        self.MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # Request envelope limit
        self.MAX_IMAGE_SIZE_BYTES = MAX_IMAGE_SIZE_BYTES
        self.SEED_SAMPLE_DATA = os.environ.get("SEED_SAMPLE_DATA", "true").lower() == "true"
