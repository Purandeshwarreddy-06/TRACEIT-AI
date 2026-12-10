"""Comprehensive automated unittest suite for TRACEIT AI."""

import io
import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock

from app import create_app
from config import Config
from services.database import FirestoreRepository, MemoryRepository
from services.gemini_client import GeminiAPIError, GeminiClient
from services.storage import ImageStorageService


VALID_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c\x84"
    b"\x00\x00\x00\nIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)

VALID_JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


def _make_test_app(seed_samples: bool = True, gemini_client=None, cleanup_dirs=None):
    cfg = Config()
    cfg.TESTING = True
    cfg.DB_BACKEND = "memory"
    cfg.STORAGE_BACKEND = "local"
    cfg.LOCAL_UPLOAD_DIR = tempfile.mkdtemp(prefix="traceit_test_uploads_")
    if cleanup_dirs is not None:
        cleanup_dirs.append(cfg.LOCAL_UPLOAD_DIR)
    cfg.SEED_SAMPLE_DATA = seed_samples
    cfg.GEMINI_API_KEY = ""
    repo = MemoryRepository()
    storage = ImageStorageService(backend="local", local_dir=cfg.LOCAL_UPLOAD_DIR)
    gemini = gemini_client or GeminiClient(api_key="")
    return create_app(config=cfg, repo=repo, storage=storage, gemini=gemini)


class TraceItAITestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._temp_dirs = []
        self.app = _make_test_app(seed_samples=True, cleanup_dirs=self._temp_dirs)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)

    def test_01_dashboard_and_sample_labeling(self) -> None:
        res = self.client.get("/api/dashboard")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertGreaterEqual(data["metrics"]["total_lost"], 2)
        self.assertGreaterEqual(data["metrics"]["total_found"], 2)
        self.assertGreaterEqual(data["metrics"]["sample_matches"], 1)
        self.assertEqual(data["metrics"]["genuine_matches"], 0)

        # Ensure sample private clues are never exposed publicly
        reports_res = self.client.get("/api/reports")
        self.assertEqual(reports_res.status_code, 200)
        for rep in reports_res.get_json()["reports"]:
            self.assertNotIn("private_clue", rep)
            self.assertTrue(rep["is_sample"])

    def test_02_report_creation_with_image_and_private_clue_redaction(self) -> None:
        secret_clue = "Engraved initials R.K. inside battery lid 9981"
        res = self.client.post(
            "/api/reports",
            data={
                "report_type": "lost",
                "item_name": "Silver Dell PowerBank",
                "category": "Electronics",
                "description": "Silver aluminum portable charger with minor scratch on corner.",
                "event_datetime": "2026-12-10T09:00",
                "location": "NIAT Library Second Floor",
                "private_clue": secret_clue,
                "photo": (io.BytesIO(VALID_PNG_BYTES), "charger.png", "image/png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(res.status_code, 201)
        rep = res.get_json()["report"]
        self.assertEqual(rep["item_name"], "Silver Dell PowerBank")
        self.assertFalse(rep["is_sample"])
        self.assertTrue(rep["has_private_clue"])
        self.assertNotIn("private_clue", rep)
        self.assertIsNotNone(rep["image_filename"])
        self.assertRegex(rep["image_filename"], r"^[0-9a-f]{32}\.png$")
        self.assertNotEqual(rep["image_filename"], "charger.png")

        # Image can be served safely via backend proxy
        img_res = self.client.get(f"/api/images/{rep['image_filename']}")
        self.assertEqual(img_res.status_code, 200)
        self.assertEqual(img_res.data, VALID_PNG_BYTES)
        self.assertEqual(img_res.headers.get("X-Content-Type-Options"), "nosniff")

        # Private clue must never appear anywhere in public reports list
        all_reports = self.client.get("/api/reports").get_data(as_text=True)
        self.assertNotIn(secret_clue, all_reports)

    def test_03_invalid_input_and_html_injection_protection(self) -> None:
        # Missing required fields
        bad_res = self.client.post(
            "/api/reports",
            json={"report_type": "lost", "item_name": ""},
        )
        self.assertEqual(bad_res.status_code, 400)

        # Invalid category
        cat_res = self.client.post(
            "/api/reports",
            json={
                "report_type": "found",
                "item_name": "Blue Pen",
                "category": "Spaceships",
                "description": "Found a pen",
                "event_datetime": "2026-12-10T10:00",
                "location": "Hall A",
            },
        )
        self.assertEqual(cat_res.status_code, 400)

        # HTML injection attempt is sanitized
        xss_res = self.client.post(
            "/api/reports",
            json={
                "report_type": "found",
                "item_name": "<script>alert('xss')</script>Blue Keychain",
                "category": "Keys",
                "description": "<img src=x onerror=alert(1)>Found near main gate.",
                "event_datetime": "2026-12-10T10:30",
                "location": "Main Gate",
            },
        )
        self.assertEqual(xss_res.status_code, 201)
        rep = xss_res.get_json()["report"]
        self.assertNotIn("<script>", rep["item_name"])
        self.assertNotIn("<img", rep["description"])

        # Path traversal & invalid image identifiers are rejected
        trav_res = self.client.get("/api/images/..%2F..%2Fapp.py")
        self.assertIn(trav_res.status_code, (400, 404))
        bad_id_res = self.client.get("/api/images/not-a-valid-hex-id.png")
        self.assertEqual(bad_id_res.status_code, 400)

    def test_04_image_validation_rules(self) -> None:
        # 1) Reject oversized image (> 1 MB)
        oversized = b"\x89PNG\r\n\x1a\n" + (b"0" * (1024 * 1024 + 50))
        big_res = self.client.post(
            "/api/reports",
            data={
                "report_type": "lost",
                "item_name": "Oversized Photo Item",
                "category": "Other",
                "description": "Testing max image size",
                "event_datetime": "2026-12-10T10:00",
                "location": "Lab",
                "photo": (io.BytesIO(oversized), "huge.png", "image/png"),
            },
            content_type="multipart/form-data",
        )
        self.assertIn(big_res.status_code, (400, 413))

        # 2) Reject fake image payload pretending to be JPEG
        fake_res = self.client.post(
            "/api/reports",
            data={
                "report_type": "found",
                "item_name": "Fake Image Item",
                "category": "Other",
                "description": "Testing magic bytes validation",
                "event_datetime": "2026-12-10T10:00",
                "location": "Lab",
                "photo": (io.BytesIO(b"<html><script>alert(1)</script></html>"), "evil.jpg", "image/jpeg"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(fake_res.status_code, 400)

        # 4) Reject 0-byte empty image upload
        empty_res = self.client.post(
            "/api/reports",
            data={
                "report_type": "found",
                "item_name": "Empty Image Item",
                "category": "Other",
                "description": "Testing empty image rejection",
                "event_datetime": "2026-12-10T10:00",
                "location": "Lab",
                "photo": (io.BytesIO(b""), "empty.png", "image/png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(empty_res.status_code, 400)

        # 3) Reject MIME mismatch (PNG bytes declared as image/jpeg)
        mismatch_res = self.client.post(
            "/api/reports",
            data={
                "report_type": "found",
                "item_name": "Mismatch Item",
                "category": "Other",
                "description": "Testing MIME mismatch",
                "event_datetime": "2026-12-10T10:00",
                "location": "Lab",
                "photo": (io.BytesIO(VALID_PNG_BYTES), "photo.jpg", "image/jpeg"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(mismatch_res.status_code, 400)

    def test_05_match_scoring_detective_mode_verification_and_recovery(self) -> None:
        secret_clue = "Blue silicon sleeve has sticker NIAT2026 and serial ends 4472"
        lost_res = self.client.post(
            "/api/reports",
            data={
                "report_type": "lost",
                "item_name": "Black Portable SSD 1TB",
                "category": "Electronics",
                "description": "Matte black Samsung T7 SSD in a blue silicone sleeve.",
                "event_datetime": "2026-12-10T08:00",
                "location": "NIAT Auditorium Block C",
                "private_clue": secret_clue,
                "photo": (io.BytesIO(VALID_JPEG_BYTES), "ssd.jpg", "image/jpeg"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(lost_res.status_code, 201)
        lost_id = lost_res.get_json()["report"]["id"]

        found_res = self.client.post(
            "/api/reports",
            json={
                "report_type": "found",
                "item_name": "Black Portable SSD in Blue Sleeve",
                "category": "Electronics",
                "description": "Found a matte black portable SSD wrapped in a blue silicone cover near Block C.",
                "event_datetime": "2026-12-10T09:30",
                "location": "NIAT Auditorium Block C Exit",
            },
        )
        self.assertEqual(found_res.status_code, 201)
        found_id = found_res.get_json()["report"]["id"]

        # Interactive Detective Mode: INVESTIGATE MATCH
        inv_res = self.client.post(
            "/api/detective/investigate",
            json={"report_a_id": lost_id, "report_b_id": found_id},
        )
        self.assertEqual(inv_res.status_code, 200)
        match = inv_res.get_json()["match"]
        self.assertFalse(match["is_sample_match"])
        self.assertGreaterEqual(match["confidence_score"], 55)
        breakdown = match["score_breakdown"]
        self.assertEqual(
            sum(breakdown.values()),
            match["confidence_score"],
        )
        self.assertTrue(match["visual_similarities"])
        self.assertTrue(match["conflicting_evidence"])
        self.assertTrue(match["recommended_next_step"])

        match_id = match["id"]

        # Verification Step 1: Request private questions (clue must NOT leak!)
        req_ver = self.client.post(
            "/api/verifications/request",
            json={"match_id": match_id},
        )
        self.assertEqual(req_ver.status_code, 200)
        ver_payload = req_ver.get_json()["verification"]
        self.assertGreaterEqual(len(ver_payload["questions"]), 1)
        self.assertNotIn("NIAT2026", json.dumps(ver_payload))
        self.assertNotIn("4472", json.dumps(ver_payload))

        # Security check: cannot jump directly to recovered before verification & human confirm
        premature_rec = self.client.post(
            f"/api/recovery/{match_id}/complete",
            json={"handoff_note": "Trying to bypass"},
        )
        self.assertEqual(premature_rec.status_code, 400)

        # Security check: cannot tamper with verification outcome fields
        tamper_res = self.client.post(
            f"/api/verifications/{match_id}/submit",
            json={
                "answers": [{"id": "q1", "answer": "Sticker NIAT2026"}],
                "human_confirmed": True,
                "status": "verified",
            },
        )
        self.assertEqual(tamper_res.status_code, 400)

        # Verification Step 2: Submit genuine answers matching private clue
        sub_res = self.client.post(
            f"/api/verifications/{match_id}/submit",
            json={
                "answers": [
                    {"id": "q1", "answer": "Blue silicon sleeve has sticker NIAT2026 and serial ends 4472"},
                    {"id": "q2", "answer": "Lost around 8am in NIAT Auditorium Block C"},
                    {"id": "q3", "answer": "Matte black Samsung T7 SSD"},
                ]
            },
        )
        self.assertEqual(sub_res.status_code, 200)
        sub_data = sub_res.get_json()
        self.assertEqual(sub_data["verification"]["ai_assessment"]["assessment"], "passed")
        self.assertTrue(sub_data["verification"]["ai_assessment"]["requires_human_confirmation"])
        # AI alone must NOT certify ownership!
        self.assertEqual(sub_data["match"]["case_status"], "verification_requested")

        # Verification Step 3: Explicit Human Confirmation
        conf_res = self.client.post(
            f"/api/verifications/{match_id}/confirm",
            json={"reviewer_note": "Verified sticker and serial digits in person."},
        )
        self.assertEqual(conf_res.status_code, 200)
        self.assertEqual(conf_res.get_json()["match"]["case_status"], "verified")

        # Recovery Step 4: Mark as Recovered
        rec_res = self.client.post(
            f"/api/recovery/{match_id}/complete",
            json={"handoff_note": "Returned to owner at Helpdesk."},
        )
        self.assertEqual(rec_res.status_code, 200)
        rec_match = rec_res.get_json()["match"]
        self.assertEqual(rec_match["case_status"], "recovered")
        self.assertGreaterEqual(len(rec_match["timeline"]), 5)

        # Also verify human rejection reopens a pending verification case cleanly
        rej_res = self.client.post(
            "/api/verifications/sample-match-301/request"
        )
        self.assertEqual(rej_res.status_code, 404)  # route is /api/verifications/request
        req_sample = self.client.post(
            "/api/verifications/request",
            json={"match_id": "sample-match-301"},
        )
        self.assertEqual(req_sample.status_code, 200)
        rej_sample = self.client.post(
            "/api/verifications/sample-match-301/reject",
            json={"reviewer_note": "Claimant could not identify hidden item."},
        )
        self.assertEqual(rej_sample.status_code, 200)
        self.assertEqual(rej_sample.get_json()["match"]["case_status"], "pending")

        # Verify notifications generated across workflow
        notifs = self.client.get("/api/notifications").get_json()["notifications"]
        event_types = {n["event_type"] for n in notifs}
        self.assertIn("match_discovered", event_types)
        self.assertIn("verification_requested", event_types)
        self.assertIn("verification_completed", event_types)
        self.assertIn("recovery_updated", event_types)

    def test_06_gemini_api_error_handling(self) -> None:
        failing_sdk = MagicMock()
        failing_sdk.models.generate_content.side_effect = RuntimeError("Upstream 503 Unavailable")
        gemini = GeminiClient(api_key="test-key", sdk_client=failing_sdk)
        app = _make_test_app(seed_samples=False, gemini_client=gemini, cleanup_dirs=self._temp_dirs)
        client = app.test_client()

        # When Gemini fails during report image analysis, Flask returns structured 502 JSON error
        res = client.post(
            "/api/reports",
            data={
                "report_type": "lost",
                "item_name": "Camera Lens",
                "category": "Electronics",
                "description": "Black 50mm lens",
                "event_datetime": "2026-12-10T11:00",
                "location": "Studio",
                "photo": (io.BytesIO(VALID_PNG_BYTES), "lens.png", "image/png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(res.status_code, 502)
        err = res.get_json()
        self.assertEqual(err["code"], "GEMINI_API_ERROR")

    def test_07_gemini_success_and_gcp_wrappers(self) -> None:
        # Test GeminiClient structured JSON parsing with mocked GenAI SDK
        mock_sdk = MagicMock()
        mock_response = MagicMock()
        mock_response.text = json.dumps(
            {
                "object_type": "Smartphone",
                "colors": ["navy", "silver"],
                "material_texture": ["glass", "aluminum"],
                "brand_or_model_cues": ["Pixel"],
                "distinctive_features": ["cracked corner"],
                "condition": "Used",
                "summary": "Navy glass smartphone with silver frame.",
            }
        )
        mock_sdk.models.generate_content.return_value = mock_response
        gemini = GeminiClient(api_key="valid-test-key", sdk_client=mock_sdk)
        vision = gemini.analyze_image(
            VALID_PNG_BYTES, "image/png", "Phone", "Electronics", "Navy phone"
        )
        self.assertEqual(vision["source"], "gemini")
        self.assertEqual(vision["object_type"], "Smartphone")

        # Test FirestoreRepository wrapper with mocked Firestore client
        mock_fs_client = MagicMock()
        docs_store = {}

        def mock_collection(name):
            col = MagicMock()

            def doc_fn(doc_id):
                doc_ref = MagicMock()
                doc_ref.set.side_effect = lambda d: docs_store.__setitem__((name, doc_id), d)
                snap = MagicMock()
                snap.exists = (name, doc_id) in docs_store
                snap.to_dict.return_value = docs_store.get((name, doc_id))
                doc_ref.get.return_value = snap
                return doc_ref

            col.document.side_effect = doc_fn
            return col

        mock_fs_client.collection.side_effect = mock_collection
        fs_repo = FirestoreRepository(client=mock_fs_client)
        fs_repo.save_report({"id": "r1", "item_name": "Keys"})
        fetched = fs_repo.get_report("r1")
        self.assertEqual(fetched["item_name"], "Keys")

        # Test GCS ImageStorageService wrapper with mocked GCS client
        mock_gcs = MagicMock()
        blob_store = {}

        def bucket_fn(_bucket_name):
            bucket = MagicMock()

            def blob_fn(path):
                blob = MagicMock()
                blob.upload_from_string.side_effect = lambda d, content_type=None: blob_store.__setitem__(path, d)
                blob.exists.side_effect = lambda: path in blob_store
                blob.download_as_bytes.side_effect = lambda: blob_store[path]
                return blob

            bucket.blob.side_effect = blob_fn
            return bucket

        mock_gcs.bucket.side_effect = bucket_fn
        gcs_storage = ImageStorageService(
            bucket_name="traceit-test-bucket", backend="gcs", gcs_client=mock_gcs
        )
        fake_name = "0123456789abcdef0123456789abcdef.png"
        uri = gcs_storage.save_image(fake_name, VALID_PNG_BYTES, "image/png")
        self.assertEqual(uri, f"gs://traceit-test-bucket/uploads/{fake_name}")
        read_bytes, mime = gcs_storage.read_image(fake_name)
        self.assertEqual(read_bytes, VALID_PNG_BYTES)
        self.assertEqual(mime, "image/png")


if __name__ == "__main__":
    unittest.main()
