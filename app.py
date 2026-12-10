"""TRACEIT AI - The Intelligent Lost & Found Detective (Flask Application)."""

from typing import Any, Dict, List, Optional
from flask import Flask, Response, jsonify, render_template, request
from werkzeug.exceptions import RequestEntityTooLarge

from config import ALLOWED_CATEGORIES, Config
from services.agents import DetectiveWorkflow
from services.database import (
    BaseRepository,
    DatabaseError,
    create_repository,
    seed_sample_records,
)
from services.gemini_client import GeminiAPIError, GeminiClient
from services.security import (
    ValidationError,
    sanitize_plain_text,
    sanitize_report_public,
    validate_category,
    validate_datetime_str,
    validate_image_bytes,
    validate_report_type,
    validate_safe_image_filename,
)
from services.storage import ImageStorageService, StorageError


def create_app(
    config: Optional[Config] = None,
    repo: Optional[BaseRepository] = None,
    storage: Optional[ImageStorageService] = None,
    gemini: Optional[GeminiClient] = None,
) -> Flask:
    """Application factory for TRACEIT AI."""
    cfg = config or Config()
    app = Flask(__name__, static_folder="static", template_folder="templates")
    app.config["SECRET_KEY"] = cfg.SECRET_KEY
    app.config["MAX_CONTENT_LENGTH"] = cfg.MAX_CONTENT_LENGTH
    app.config["TESTING"] = cfg.TESTING

    repository = repo or create_repository(cfg)
    image_storage = storage or ImageStorageService(
        bucket_name=cfg.GCS_BUCKET_NAME,
        backend=cfg.STORAGE_BACKEND,
        local_dir=cfg.LOCAL_UPLOAD_DIR,
    )
    gemini_client = gemini or GeminiClient(
        api_key=cfg.GEMINI_API_KEY,
        model=cfg.GEMINI_MODEL,
    )

    if cfg.SEED_SAMPLE_DATA:
        seed_sample_records(repository)

    workflow = DetectiveWorkflow(
        repo=repository,
        storage=image_storage,
        gemini=gemini_client,
    )

    app.extensions["traceit"] = {
        "config": cfg,
        "repo": repository,
        "storage": image_storage,
        "gemini": gemini_client,
        "workflow": workflow,
    }

    def _enrich_match(match: Dict[str, Any]) -> Dict[str, Any]:
        lost_raw = repository.get_report(match.get("lost_report_id", ""))
        found_raw = repository.get_report(match.get("found_report_id", ""))
        ver = repository.get_verification_by_match(match["id"])
        enriched = dict(match)
        enriched["lost_report"] = sanitize_report_public(lost_raw) if lost_raw else None
        enriched["found_report"] = sanitize_report_public(found_raw) if found_raw else None
        enriched["verification"] = ver
        return enriched

    @app.after_request
    def apply_security_headers(response: Response) -> Response:
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "img-src 'self' data: blob:; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "script-src 'self'; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "frame-ancestors 'none'"
        )
        return response

    @app.errorhandler(ValidationError)
    def handle_validation_error(exc: ValidationError):
        return jsonify({"error": str(exc), "code": "VALIDATION_ERROR"}), 400

    @app.errorhandler(RequestEntityTooLarge)
    def handle_payload_too_large(_exc: RequestEntityTooLarge):
        return (
            jsonify(
                {
                    "error": "Request payload too large. Uploaded images must be 1 MB or smaller.",
                    "code": "PAYLOAD_TOO_LARGE",
                }
            ),
            413,
        )

    @app.errorhandler(GeminiAPIError)
    def handle_gemini_error(exc: GeminiAPIError):
        return jsonify({"error": str(exc), "code": "GEMINI_API_ERROR"}), 502

    @app.errorhandler(StorageError)
    def handle_storage_error(exc: StorageError):
        return jsonify({"error": str(exc), "code": "STORAGE_ERROR"}), 503

    @app.errorhandler(DatabaseError)
    def handle_database_error(exc: DatabaseError):
        return jsonify({"error": str(exc), "code": "DATABASE_ERROR"}), 503

    @app.get("/")
    def index():
        return render_template("index.html", categories=ALLOWED_CATEGORIES)

    @app.get("/api/health")
    def health():
        return jsonify(
            {
                "status": "ok",
                "service": "TRACEIT AI",
                "db_backend": repository.backend_name,
                "storage_backend": image_storage.backend_mode,
                "gemini_configured": gemini_client.is_configured,
                "gemini_model": cfg.GEMINI_MODEL,
            }
        )

    @app.get("/api/dashboard")
    def dashboard():
        reports = repository.list_reports()
        matches = repository.list_matches()
        notifications = repository.list_notifications()

        lost_reports = [r for r in reports if r.get("report_type") == "lost"]
        found_reports = [r for r in reports if r.get("report_type") == "found"]
        pending_verifications = [
            m
            for m in matches
            if m.get("case_status") in ("pending", "verification_requested")
        ]
        recovered_cases = [m for m in matches if m.get("case_status") == "recovered"]
        verified_cases = [m for m in matches if m.get("case_status") == "verified"]

        genuine_matches = [m for m in matches if not m.get("is_sample_match")]
        sample_matches = [m for m in matches if m.get("is_sample_match")]

        activity: List[Dict[str, Any]] = []
        for n in notifications[:12]:
            activity.append(
                {
                    "id": n["id"],
                    "title": n["title"],
                    "message": n["message"],
                    "event_type": n["event_type"],
                    "is_sample": bool(n.get("is_sample")),
                    "timestamp": n.get("created_at"),
                }
            )

        return jsonify(
            {
                "metrics": {
                    "total_lost": len(lost_reports),
                    "total_found": len(found_reports),
                    "ai_matches": len(matches),
                    "genuine_matches": len(genuine_matches),
                    "sample_matches": len(sample_matches),
                    "pending_verifications": len(pending_verifications),
                    "verified_cases": len(verified_cases),
                    "recovered_items": len(recovered_cases),
                    "unread_notifications": sum(1 for n in notifications if not n.get("read")),
                },
                "recent_activity": activity,
                "categories": list(ALLOWED_CATEGORIES),
            }
        )

    @app.get("/api/reports")
    def list_reports():
        report_type = request.args.get("type")
        if report_type:
            report_type = validate_report_type(report_type)
        include_samples = request.args.get("include_samples", "true").lower() != "false"

        items = repository.list_reports(report_type=report_type)
        if not include_samples:
            items = [r for r in items if not r.get("is_sample")]

        return jsonify({"reports": [sanitize_report_public(r) for r in items]})

    @app.post("/api/reports")
    def create_report():
        if request.content_type and "multipart/form-data" in request.content_type:
            form = request.form
            report_type = validate_report_type(form.get("report_type"))
            item_name = sanitize_plain_text(form.get("item_name"), "Item name", max_length=120)
            category = validate_category(form.get("category"))
            description = sanitize_plain_text(
                form.get("description"), "Description", max_length=1200, allow_newlines=True
            )
            event_datetime = validate_datetime_str(form.get("event_datetime"), "Date and time")
            location = sanitize_plain_text(form.get("location"), "Location", max_length=200)
            private_clue = ""
            if report_type == "lost":
                private_clue = sanitize_plain_text(
                    form.get("private_clue"),
                    "Private ownership clue",
                    max_length=500,
                    required=False,
                    allow_newlines=True,
                )

            image_data = None
            photo = request.files.get("photo")
            if photo and photo.filename:
                raw_bytes = photo.read(cfg.MAX_IMAGE_SIZE_BYTES + 1)
                if not raw_bytes:
                    raise ValidationError("Uploaded image file is empty.")
                if len(raw_bytes) > cfg.MAX_IMAGE_SIZE_BYTES:
                    raise ValidationError("Image exceeds the 1 MB maximum size limit.")
                canonical_mime, _ext, safe_name = validate_image_bytes(
                    raw_bytes,
                    declared_mime=photo.mimetype,
                    max_size_bytes=cfg.MAX_IMAGE_SIZE_BYTES,
                )
                image_data = (raw_bytes, canonical_mime, safe_name)
        else:
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict):
                raise ValidationError("Expected JSON body or multipart/form-data.")
            report_type = validate_report_type(payload.get("report_type"))
            item_name = sanitize_plain_text(payload.get("item_name"), "Item name", max_length=120)
            category = validate_category(payload.get("category"))
            description = sanitize_plain_text(
                payload.get("description"), "Description", max_length=1200, allow_newlines=True
            )
            event_datetime = validate_datetime_str(payload.get("event_datetime"), "Date and time")
            location = sanitize_plain_text(payload.get("location"), "Location", max_length=200)
            private_clue = ""
            if report_type == "lost":
                private_clue = sanitize_plain_text(
                    payload.get("private_clue"),
                    "Private ownership clue",
                    max_length=500,
                    required=False,
                    allow_newlines=True,
                )
            image_data = None

        created = workflow.create_report(
            report_type=report_type,
            item_name=item_name,
            category=category,
            description=description,
            event_datetime=event_datetime,
            location=location,
            private_clue=private_clue,
            image_data=image_data,
        )
        return jsonify({"report": sanitize_report_public(created)}), 201

    @app.get("/api/images/<filename>")
    def serve_image(filename: str):
        safe_name = validate_safe_image_filename(filename)
        try:
            data, mime = image_storage.read_image(safe_name)
        except FileNotFoundError:
            return jsonify({"error": "Image not found.", "code": "NOT_FOUND"}), 404
        resp = Response(data, mimetype=mime)
        resp.headers["Cache-Control"] = "public, max-age=3600"
        return resp

    @app.post("/api/detective/run")
    def run_detective():
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            raise ValidationError("Invalid JSON payload.")
        report_id = payload.get("report_id")
        if report_id is not None:
            report_id = sanitize_plain_text(report_id, "report_id", max_length=64)
        include_samples = bool(payload.get("include_samples", True))

        result = workflow.run_ai_detective(
            report_id=report_id,
            include_samples=include_samples,
        )
        return jsonify(
            {
                "vision_analyzed": result["vision_analyzed"],
                "pairs_evaluated": result["pairs_evaluated"],
                "matches": [_enrich_match(m) for m in result["matches"]],
            }
        )

    @app.post("/api/detective/investigate")
    def investigate_match():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise ValidationError("Invalid JSON payload.")
        report_a_id = sanitize_plain_text(payload.get("report_a_id"), "report_a_id", max_length=64)
        report_b_id = sanitize_plain_text(payload.get("report_b_id"), "report_b_id", max_length=64)
        match = workflow.investigate_match(report_a_id, report_b_id)
        return jsonify({"match": _enrich_match(match)})

    @app.get("/api/matches")
    def list_matches():
        matches = repository.list_matches()
        return jsonify({"matches": [_enrich_match(m) for m in matches]})

    @app.get("/api/matches/<match_id>")
    def get_match(match_id: str):
        safe_id = sanitize_plain_text(match_id, "match_id", max_length=64)
        match = repository.get_match(safe_id)
        if not match:
            return jsonify({"error": "Match record not found.", "code": "NOT_FOUND"}), 404
        return jsonify({"match": _enrich_match(match)})

    @app.post("/api/verifications/request")
    def request_verification():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise ValidationError("Invalid JSON payload.")
        match_id = sanitize_plain_text(payload.get("match_id"), "match_id", max_length=64)
        ver = workflow.request_verification(match_id)
        match = repository.get_match(match_id)
        return jsonify({"verification": ver, "match": _enrich_match(match) if match else None})

    @app.post("/api/verifications/<match_id>/submit")
    def submit_verification(match_id: str):
        safe_id = sanitize_plain_text(match_id, "match_id", max_length=64)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise ValidationError("Invalid JSON payload.")

        # Block any attempt to tamper with verification outcomes directly
        forbidden_fields = {"assessment", "ai_assessment", "human_confirmed", "status", "case_status"}
        if any(k in payload for k in forbidden_fields):
            raise ValidationError(
                "Clients cannot directly modify verification results or case status."
            )

        raw_answers = payload.get("answers")
        if not isinstance(raw_answers, list) or not raw_answers:
            raise ValidationError("Verification answers are required.")

        clean_answers: List[Dict[str, str]] = []
        for idx, item in enumerate(raw_answers[:10], start=1):
            if not isinstance(item, dict):
                raise ValidationError("Each answer must be an object with 'id' and 'answer'.")
            q_id = sanitize_plain_text(item.get("id") or f"q{idx}", "Question ID", max_length=20)
            ans_text = sanitize_plain_text(
                item.get("answer"), f"Answer {idx}", max_length=600, allow_newlines=True
            )
            clean_answers.append({"id": q_id, "answer": ans_text})

        ver, updated_match = workflow.submit_verification_answers(safe_id, clean_answers)
        return jsonify({"verification": ver, "match": _enrich_match(updated_match)})

    @app.post("/api/verifications/<match_id>/confirm")
    def confirm_verification(match_id: str):
        safe_id = sanitize_plain_text(match_id, "match_id", max_length=64)
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            raise ValidationError("Invalid JSON payload.")
        note = sanitize_plain_text(
            payload.get("reviewer_note", ""),
            "Reviewer note",
            max_length=400,
            required=False,
        )
        updated_match = workflow.confirm_ownership(safe_id, reviewer_note=note)
        return jsonify({"match": _enrich_match(updated_match)})

    @app.post("/api/verifications/<match_id>/reject")
    def reject_verification(match_id: str):
        safe_id = sanitize_plain_text(match_id, "match_id", max_length=64)
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            raise ValidationError("Invalid JSON payload.")
        note = sanitize_plain_text(
            payload.get("reviewer_note", ""),
            "Reviewer note",
            max_length=400,
            required=False,
        )
        updated_match = workflow.reject_verification(safe_id, reviewer_note=note)
        return jsonify({"match": _enrich_match(updated_match)})

    @app.post("/api/recovery/<match_id>/complete")
    def complete_recovery(match_id: str):
        safe_id = sanitize_plain_text(match_id, "match_id", max_length=64)
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            raise ValidationError("Invalid JSON payload.")
        note = sanitize_plain_text(
            payload.get("handoff_note", ""),
            "Handoff note",
            max_length=400,
            required=False,
        )
        updated_match = workflow.mark_recovered(safe_id, handoff_note=note)
        return jsonify({"match": _enrich_match(updated_match)})

    @app.get("/api/notifications")
    def list_notifications():
        return jsonify({"notifications": repository.list_notifications()})

    @app.post("/api/notifications/<notif_id>/read")
    def mark_notification_read(notif_id: str):
        safe_id = sanitize_plain_text(notif_id, "notif_id", max_length=64)
        notif = repository.get_notification(safe_id)
        if not notif:
            return jsonify({"error": "Notification not found.", "code": "NOT_FOUND"}), 404
        notif["read"] = True
        saved = repository.save_notification(notif)
        return jsonify({"notification": saved})

    @app.get("/api/recovery")
    def recovery_history():
        matches = repository.list_matches()
        return jsonify({"cases": [_enrich_match(m) for m in matches]})

    return app


app = create_app()

if __name__ == "__main__":
    cfg = app.extensions["traceit"]["config"]
    app.run(host="0.0.0.0", port=cfg.PORT, debug=cfg.DEBUG)
