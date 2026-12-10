"""Persistence layer supporting Google Cloud Firestore and in-memory mode."""

from copy import deepcopy
from datetime import datetime, timezone
import os
import threading
from typing import Any, Dict, List, Optional
import uuid


class DatabaseError(RuntimeError):
    """Raised when database read/write operations fail."""


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class BaseRepository:
    """Abstract interface for TRACEIT AI persistence."""

    backend_name: str = "base"

    def save_report(self, report: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def get_report(self, report_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def list_reports(self, report_type: Optional[str] = None) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def save_match(self, match: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def get_match(self, match_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def find_match_by_pair(
        self, lost_report_id: str, found_report_id: str
    ) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def list_matches(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def save_verification(self, verification: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def get_verification(self, verification_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def get_verification_by_match(self, match_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def list_verifications(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def save_notification(self, notification: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def get_notification(self, notification_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def list_notifications(self) -> List[Dict[str, Any]]:
        raise NotImplementedError


class MemoryRepository(BaseRepository):
    """Thread-safe in-memory store for local zero-config development and unit tests."""

    backend_name = "memory"

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._reports: Dict[str, Dict[str, Any]] = {}
        self._matches: Dict[str, Dict[str, Any]] = {}
        self._verifications: Dict[str, Dict[str, Any]] = {}
        self._notifications: Dict[str, Dict[str, Any]] = {}

    def save_report(self, report: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            record = deepcopy(report)
            self._reports[record["id"]] = record
            return deepcopy(record)

    def get_report(self, report_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            rec = self._reports.get(report_id)
            return deepcopy(rec) if rec else None

    def list_reports(self, report_type: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._reports.values())
            if report_type:
                items = [r for r in items if r.get("report_type") == report_type]
            items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
            return deepcopy(items)

    def save_match(self, match: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            record = deepcopy(match)
            self._matches[record["id"]] = record
            return deepcopy(record)

    def get_match(self, match_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            rec = self._matches.get(match_id)
            return deepcopy(rec) if rec else None

    def find_match_by_pair(
        self, lost_report_id: str, found_report_id: str
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            for rec in self._matches.values():
                if (
                    rec.get("lost_report_id") == lost_report_id
                    and rec.get("found_report_id") == found_report_id
                ):
                    return deepcopy(rec)
            return None

    def list_matches(self) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._matches.values())
            items.sort(key=lambda x: x.get("updated_at", x.get("created_at", "")), reverse=True)
            return deepcopy(items)

    def save_verification(self, verification: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            record = deepcopy(verification)
            self._verifications[record["id"]] = record
            return deepcopy(record)

    def get_verification(self, verification_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            rec = self._verifications.get(verification_id)
            return deepcopy(rec) if rec else None

    def get_verification_by_match(self, match_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            matches = [
                v for v in self._verifications.values() if v.get("match_id") == match_id
            ]
            if not matches:
                return None
            matches.sort(key=lambda x: x.get("created_at", ""), reverse=True)
            return deepcopy(matches[0])

    def list_verifications(self) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._verifications.values())
            items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
            return deepcopy(items)

    def save_notification(self, notification: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            record = deepcopy(notification)
            self._notifications[record["id"]] = record
            return deepcopy(record)

    def get_notification(self, notification_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            rec = self._notifications.get(notification_id)
            return deepcopy(rec) if rec else None

    def list_notifications(self) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._notifications.values())
            items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
            return deepcopy(items)


class FirestoreRepository(BaseRepository):
    """Google Cloud Firestore persistence implementation."""

    backend_name = "firestore"

    def __init__(
        self,
        project_id: str = "",
        collection_prefix: str = "traceit_",
        client: Optional[object] = None,
    ) -> None:
        self.prefix = collection_prefix
        try:
            if client is None:
                from google.cloud import firestore  # type: ignore

                self._client = (
                    firestore.Client(project=project_id)
                    if project_id
                    else firestore.Client()
                )
            else:
                self._client = client
        except Exception as exc:
            raise DatabaseError(f"Failed to initialize Firestore client: {exc}") from exc

    def _col(self, name: str):
        return self._client.collection(f"{self.prefix}{name}")

    def _put(self, col_name: str, record: Dict[str, Any]) -> Dict[str, Any]:
        try:
            data = deepcopy(record)
            self._col(col_name).document(data["id"]).set(data)
            return data
        except Exception as exc:
            raise DatabaseError(f"Firestore write failed on '{col_name}': {exc}") from exc

    def _get(self, col_name: str, doc_id: str) -> Optional[Dict[str, Any]]:
        try:
            snap = self._col(col_name).document(doc_id).get()
            if not getattr(snap, "exists", False):
                return None
            return deepcopy(snap.to_dict())
        except Exception as exc:
            raise DatabaseError(f"Firestore read failed on '{col_name}': {exc}") from exc

    def _list(self, col_name: str) -> List[Dict[str, Any]]:
        try:
            docs = self._col(col_name).stream()
            return [deepcopy(d.to_dict()) for d in docs]
        except Exception as exc:
            raise DatabaseError(f"Firestore list failed on '{col_name}': {exc}") from exc

    def save_report(self, report: Dict[str, Any]) -> Dict[str, Any]:
        return self._put("reports", report)

    def get_report(self, report_id: str) -> Optional[Dict[str, Any]]:
        return self._get("reports", report_id)

    def list_reports(self, report_type: Optional[str] = None) -> List[Dict[str, Any]]:
        items = self._list("reports")
        if report_type:
            items = [r for r in items if r.get("report_type") == report_type]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items

    def save_match(self, match: Dict[str, Any]) -> Dict[str, Any]:
        return self._put("matches", match)

    def get_match(self, match_id: str) -> Optional[Dict[str, Any]]:
        return self._get("matches", match_id)

    def find_match_by_pair(
        self, lost_report_id: str, found_report_id: str
    ) -> Optional[Dict[str, Any]]:
        for rec in self._list("matches"):
            if (
                rec.get("lost_report_id") == lost_report_id
                and rec.get("found_report_id") == found_report_id
            ):
                return rec
        return None

    def list_matches(self) -> List[Dict[str, Any]]:
        items = self._list("matches")
        items.sort(key=lambda x: x.get("updated_at", x.get("created_at", "")), reverse=True)
        return items

    def save_verification(self, verification: Dict[str, Any]) -> Dict[str, Any]:
        return self._put("verifications", verification)

    def get_verification(self, verification_id: str) -> Optional[Dict[str, Any]]:
        return self._get("verifications", verification_id)

    def get_verification_by_match(self, match_id: str) -> Optional[Dict[str, Any]]:
        items = [v for v in self._list("verifications") if v.get("match_id") == match_id]
        if not items:
            return None
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items[0]

    def list_verifications(self) -> List[Dict[str, Any]]:
        items = self._list("verifications")
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items

    def save_notification(self, notification: Dict[str, Any]) -> Dict[str, Any]:
        return self._put("notifications", notification)

    def get_notification(self, notification_id: str) -> Optional[Dict[str, Any]]:
        return self._get("notifications", notification_id)

    def list_notifications(self) -> List[Dict[str, Any]]:
        items = self._list("notifications")
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items


def create_repository(config: Any) -> BaseRepository:
    """Create the appropriate repository based on config and runtime environment."""
    mode = getattr(config, "DB_BACKEND", "auto")
    if mode == "memory" or getattr(config, "TESTING", False):
        return MemoryRepository()

    has_gcp_env = bool(
        getattr(config, "GCP_PROJECT", "")
        or os.environ.get("FIRESTORE_EMULATOR_HOST")
        or os.environ.get("K_SERVICE")
        or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    )

    if mode == "firestore" or (mode == "auto" and has_gcp_env):
        return FirestoreRepository(
            project_id=getattr(config, "GCP_PROJECT", ""),
            collection_prefix=getattr(config, "FIRESTORE_COLLECTION_PREFIX", "traceit_"),
        )
    return MemoryRepository()


def seed_sample_records(repo: BaseRepository) -> None:
    """Seed clearly labeled sample demonstration records if not already present."""
    existing = repo.list_reports()
    if any(r.get("is_sample") for r in existing):
        return

    now = utc_now_iso()
    sample_reports = [
        {
            "id": "sample-lost-101",
            "case_ref": "DEMO-L-101",
            "report_type": "lost",
            "item_name": "Sony WH-1000XM5 Wireless Headphones",
            "category": "Electronics",
            "description": (
                "Midnight blue over-ear noise cancelling headphones inside a matte grey "
                "hard-shell zip case. Small silver scuff near the left hinge."
            ),
            "event_datetime": "2026-12-09T14:30:00",
            "location": "NIAT Main Auditorium, Row F",
            "image_filename": None,
            "image_mime": None,
            "vision_analysis": {
                "summary": "Text-reported dark navy over-ear headphones in grey protective case.",
                "colors": ["midnight blue", "matte grey"],
                "distinctive_features": ["left hinge scuff", "zippered hard case"],
                "object_type": "Over-ear wireless headphones",
                "source": "sample_demo",
            },
            "private_clue": "Inside the mesh pocket is a metallic blue guitar pick stamped 'NIAT-26'.",
            "is_sample": True,
            "status": "matched",
            "created_at": "2026-12-09T15:00:00+00:00",
            "updated_at": now,
        },
        {
            "id": "sample-found-201",
            "case_ref": "DEMO-F-201",
            "report_type": "found",
            "item_name": "Dark Blue Over-Ear Headphones in Grey Case",
            "category": "Electronics",
            "description": (
                "Found a grey zippered headphone case under seat F12 after the tech keynote. "
                "Headphones inside are deep blue with minor wear on the left swivel."
            ),
            "event_datetime": "2026-12-09T16:15:00",
            "location": "NIAT Main Auditorium Exit Gate B",
            "image_filename": None,
            "image_mime": None,
            "vision_analysis": {
                "summary": "Dark blue over-ear headphones with grey fabric carrying case.",
                "colors": ["deep blue", "grey"],
                "distinctive_features": ["minor wear on left swivel", "zippered pouch"],
                "object_type": "Over-ear headphones",
                "source": "sample_demo",
            },
            "private_clue": "",
            "is_sample": True,
            "status": "matched",
            "created_at": "2026-12-09T16:30:00+00:00",
            "updated_at": now,
        },
        {
            "id": "sample-lost-102",
            "case_ref": "DEMO-L-102",
            "report_type": "lost",
            "item_name": "Matte Black Leather Cardholder Wallet",
            "category": "Wallets & IDs",
            "description": (
                "Slim RFID leather cardholder with brushed gunmetal money clip and orange "
                "stitching along the top edge."
            ),
            "event_datetime": "2026-12-09T11:10:00",
            "location": "PromptWars Innovation Lab, Desk 14",
            "image_filename": None,
            "image_mime": None,
            "vision_analysis": {
                "summary": "Slim black leather cardholder with orange accent stitching.",
                "colors": ["black", "orange", "gunmetal"],
                "distinctive_features": ["gunmetal clip", "orange top stitching"],
                "object_type": "Cardholder wallet",
                "source": "sample_demo",
            },
            "private_clue": "Holds a metro smartcard ending in 4821 and a folded yellow sticky note.",
            "is_sample": True,
            "status": "open",
            "created_at": "2026-12-09T11:45:00+00:00",
            "updated_at": now,
        },
        {
            "id": "sample-found-202",
            "case_ref": "DEMO-F-202",
            "report_type": "found",
            "item_name": "Black Slim Cardholder with Orange Stitch",
            "category": "Wallets & IDs",
            "description": (
                "Picked up a slim black leather wallet near the Innovation Lab coffee counter. "
                "Has a dark metal clip on the back and orange thread detailing."
            ),
            "event_datetime": "2026-12-09T12:05:00",
            "location": "Innovation Lab Coffee Counter",
            "image_filename": None,
            "image_mime": None,
            "vision_analysis": {
                "summary": "Black leather cardholder with dark metal clip and orange stitching.",
                "colors": ["black", "orange", "dark metal"],
                "distinctive_features": ["metal clip", "orange thread"],
                "object_type": "Cardholder wallet",
                "source": "sample_demo",
            },
            "private_clue": "",
            "is_sample": True,
            "status": "open",
            "created_at": "2026-12-09T12:20:00+00:00",
            "updated_at": now,
        },
    ]

    for report in sample_reports:
        repo.save_report(report)

    sample_match = {
        "id": "sample-match-301",
        "case_code": "CASE-DEMO-301",
        "lost_report_id": "sample-lost-101",
        "found_report_id": "sample-found-201",
        "confidence_score": 89,
        "score_breakdown": {
            "visual_similarity": 27,
            "description_similarity": 28,
            "category_match": 15,
            "location_relevance": 10,
            "temporal_relevance": 9,
        },
        "visual_similarities": [
            "Both records describe deep/midnight blue over-ear headphones.",
            "Both mention a matte grey zippered protective carrying case.",
            "Wear/scuff on the left hinge/swivel aligns across both reports.",
        ],
        "description_similarities": [
            "Headphone style, case color, and left-side cosmetic mark match closely.",
            "Found near seat F12, matching the lost report's Row F location.",
        ],
        "matching_evidence": [
            "Exact category match: Electronics",
            "Location alignment: NIAT Main Auditorium (Row F vs Exit Gate B / seat F12)",
            "Chronological plausibility: Found 1h 45m after lost timestamp",
        ],
        "conflicting_evidence": [
            "Brand 'Sony WH-1000XM5' is stated in the lost report but unconfirmed in the found report.",
        ],
        "date_location_relevance": (
            "Found 1 hour 45 minutes after reported loss inside the same NIAT Main Auditorium venue."
        ),
        "investigation_summary": (
            "[SAMPLE DEMONSTRATION CASE] High-confidence candidate match (89%). Visual descriptors, "
            "left-hinge wear, venue, and timeline strongly align. Private ownership verification is "
            "recommended before releasing the item."
        ),
        "recommended_next_step": (
            "Run Ownership Verification to ask the claimant about the hidden item stored inside the case pocket."
        ),
        "analysis_source": "sample_demo",
        "is_sample_match": True,
        "case_status": "pending",
        "timeline": [
            {
                "timestamp": "2026-12-09T15:00:00+00:00",
                "event": "Lost Report Logged",
                "actor": "Sample Demo",
                "details": "DEMO-L-101 registered for Sony WH-1000XM5 Wireless Headphones.",
            },
            {
                "timestamp": "2026-12-09T16:30:00+00:00",
                "event": "Found Report Logged",
                "actor": "Sample Demo",
                "details": "DEMO-F-201 registered at NIAT Main Auditorium Exit Gate B.",
            },
            {
                "timestamp": "2026-12-09T16:31:00+00:00",
                "event": "AI Match Discovered (89%)",
                "actor": "Match Investigator Agent",
                "details": "Sample demonstration match flagged for ownership verification.",
            },
        ],
        "created_at": "2026-12-09T16:31:00+00:00",
        "updated_at": now,
    }
    repo.save_match(sample_match)

    sample_notif = {
        "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, "traceit-sample-notif-1")),
        "event_type": "match_discovered",
        "title": "[SAMPLE DEMO] Possible Match Discovered (89%)",
        "message": (
            "Sample demonstration match between DEMO-L-101 (Sony WH-1000XM5) and "
            "DEMO-F-201 (Dark Blue Over-Ear Headphones)."
        ),
        "match_id": "sample-match-301",
        "is_sample": True,
        "read": False,
        "created_at": "2026-12-09T16:31:00+00:00",
    }
    repo.save_notification(sample_notif)
