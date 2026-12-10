"""Image storage abstraction backed by Google Cloud Storage with safe temp fallback."""

import os
import tempfile
from typing import Optional, Tuple

from services.security import detect_image_format, validate_safe_image_filename


class StorageError(RuntimeError):
    """Raised when image storage operations fail."""


class ImageStorageService:
    """Stores and retrieves uploaded photographs without committing them to git."""

    def __init__(
        self,
        bucket_name: str = "",
        backend: str = "auto",
        local_dir: str = "",
        gcs_client: Optional[object] = None,
    ) -> None:
        self.bucket_name = bucket_name.strip()
        self.backend_mode = self._resolve_backend(backend, self.bucket_name, gcs_client)
        self._gcs_client = gcs_client
        self._bucket = None

        if self.backend_mode == "gcs":
            self._init_gcs()
        else:
            base_dir = local_dir.strip() or os.path.join(
                tempfile.gettempdir(), "traceit_ai_uploads"
            )
            os.makedirs(base_dir, exist_ok=True)
            self.local_dir = base_dir

    @staticmethod
    def _resolve_backend(
        backend: str, bucket_name: str, gcs_client: Optional[object]
    ) -> str:
        if backend == "local":
            return "local"
        if backend == "gcs":
            if not bucket_name and gcs_client is None:
                raise StorageError("GCS_BUCKET_NAME must be configured for gcs storage.")
            return "gcs"
        if bucket_name or gcs_client is not None:
            return "gcs"
        return "local"

    def _init_gcs(self) -> None:
        try:
            if self._gcs_client is None:
                from google.cloud import storage  # type: ignore

                self._gcs_client = storage.Client()
            self._bucket = self._gcs_client.bucket(self.bucket_name)
        except Exception as exc:
            raise StorageError(f"Failed to initialize Google Cloud Storage: {exc}") from exc

    def save_image(self, filename: str, data: bytes, content_type: str) -> str:
        """Persist validated image bytes under a random safe filename."""
        safe_name = validate_safe_image_filename(filename)
        if self.backend_mode == "gcs":
            try:
                blob = self._bucket.blob(f"uploads/{safe_name}")
                blob.upload_from_string(data, content_type=content_type)
                return f"gs://{self.bucket_name}/uploads/{safe_name}"
            except Exception as exc:
                raise StorageError(f"GCS upload failed: {exc}") from exc

        target_path = os.path.join(self.local_dir, safe_name)
        try:
            with open(target_path, "wb") as handle:
                handle.write(data)
            return target_path
        except OSError as exc:
            raise StorageError(f"Local image write failed: {exc}") from exc

    def read_image(self, filename: str) -> Tuple[bytes, str]:
        """Read stored image bytes and canonical MIME type."""
        safe_name = validate_safe_image_filename(filename)
        if self.backend_mode == "gcs":
            try:
                blob = self._bucket.blob(f"uploads/{safe_name}")
                if not blob.exists():
                    raise FileNotFoundError(safe_name)
                data = blob.download_as_bytes()
            except FileNotFoundError:
                raise
            except Exception as exc:
                raise StorageError(f"GCS download failed: {exc}") from exc
        else:
            target_path = os.path.join(self.local_dir, safe_name)
            if not os.path.isfile(target_path):
                raise FileNotFoundError(safe_name)
            try:
                with open(target_path, "rb") as handle:
                    data = handle.read()
            except OSError as exc:
                raise StorageError(f"Local image read failed: {exc}") from exc

        detected = detect_image_format(data)
        mime = detected[0] if detected else "application/octet-stream"
        return data, mime
