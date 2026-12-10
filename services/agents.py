"""Four coordinated logical AI agents and unified detective workflow."""

from datetime import datetime
import re
from typing import Any, Dict, List, Optional, Tuple
import uuid

from services.database import BaseRepository, utc_now_iso
from services.gemini_client import GeminiAPIError, GeminiClient
from services.security import (
    ValidationError,
    sanitize_report_public,
    validate_case_transition,
)
from services.storage import ImageStorageService


RELATED_CATEGORY_GROUPS = (
    {"Wallets & IDs", "Documents", "Bags & Luggage"},
    {"Electronics", "Accessories"},
    {"Jewelry & Watches", "Accessories"},
)


def _tokens(text: str) -> set:
    stop = {
        "the", "and", "for", "with", "that", "this", "from", "near", "into",
        "was", "were", "are", "has", "have", "had", "lost", "found", "item",
        "very", "some", "inside", "around", "after", "before", "under", "park",
    }
    return {t for t in re.findall(r"[a-z0-9]{2,}", (text or "").lower()) if t not in stop}


def _parse_dt(iso_str: str) -> Optional[datetime]:
    if not iso_str:
        return None
    try:
        return datetime.fromisoformat(iso_str.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


class VisionAnalystAgent:
    """Agent A: Analyses uploaded photographs and extracts visual characteristics."""

    name = "Vision Analyst"

    def __init__(self, gemini: GeminiClient, storage: ImageStorageService) -> None:
        self.gemini = gemini
        self.storage = storage

    def analyze(self, report: Dict[str, Any]) -> Dict[str, Any]:
        image_bytes: Optional[bytes] = None
        image_mime: Optional[str] = report.get("image_mime")
        if report.get("image_filename"):
            try:
                image_bytes, detected_mime = self.storage.read_image(report["image_filename"])
                image_mime = image_mime or detected_mime
            except FileNotFoundError:
                image_bytes = None

        analysis = self.gemini.analyze_image(
            image_bytes=image_bytes,
            mime_type=image_mime,
            item_name=report.get("item_name", ""),
            category=report.get("category", ""),
            description=report.get("description", ""),
        )
        report["vision_analysis"] = analysis
        return analysis


class MatchInvestigatorAgent:
    """Agent B: Searches candidate records, evaluates similarities, and scores matches."""

    name = "Match Investigator"

    def __init__(self, gemini: GeminiClient) -> None:
        self.gemini = gemini

    @staticmethod
    def _categories_related(cat_a: str, cat_b: str) -> bool:
        return any(cat_a in grp and cat_b in grp for grp in RELATED_CATEGORY_GROUPS)

    def score_pair(
        self, lost_report: Dict[str, Any], found_report: Dict[str, Any]
    ) -> Dict[str, Any]:
        lost_pub = sanitize_report_public(lost_report)
        found_pub = sanitize_report_public(found_report)

        # 1. Category Match (0 - 15)
        cat_a = lost_pub.get("category", "")
        cat_b = found_pub.get("category", "")
        if cat_a == cat_b:
            category_score = 15
            cat_match_note = f"Exact category match: {cat_a}"
            cat_conflict = None
        elif self._categories_related(cat_a, cat_b):
            category_score = 7
            cat_match_note = f"Related categories: {cat_a} vs {cat_b}"
            cat_conflict = f"Different exact categories ({cat_a} vs {cat_b})."
        else:
            category_score = 0
            cat_match_note = None
            cat_conflict = f"Category mismatch: Lost '{cat_a}' vs Found '{cat_b}'."

        # 2. Location Relevance (0 - 10)
        loc_a = _tokens(lost_pub.get("location", ""))
        loc_b = _tokens(found_pub.get("location", ""))
        loc_overlap = sorted(loc_a & loc_b)
        if loc_a and loc_b:
            loc_ratio = len(loc_overlap) / max(1, min(len(loc_a), len(loc_b)))
            location_score = min(10, int(round(loc_ratio * 10)))
        else:
            location_score = 2
        if loc_overlap:
            loc_note = f"Shared location markers: {', '.join(loc_overlap)}"
            loc_conflict = None
        else:
            loc_note = f"Different locations reported ('{lost_pub.get('location')}' vs '{found_pub.get('location')}')"
            loc_conflict = (
                f"No overlapping location keywords between '{lost_pub.get('location')}' and '{found_pub.get('location')}'."
            )

        # 3. Temporal Relevance (0 - 10)
        dt_lost = _parse_dt(lost_pub.get("event_datetime", ""))
        dt_found = _parse_dt(found_pub.get("event_datetime", ""))
        time_conflict = None
        if dt_lost and dt_found:
            delta_hours = (dt_found - dt_lost).total_seconds() / 3600.0
            if delta_hours < -1.0:
                temporal_score = 1
                time_note = f"Found timestamp is {abs(delta_hours):.1f}h earlier than lost timestamp."
                time_conflict = (
                    f"Chronological conflict: found ({found_pub.get('event_datetime')}) "
                    f"precedes reported loss ({lost_pub.get('event_datetime')})."
                )
            elif delta_hours <= 24:
                temporal_score = 10
                time_note = f"Found {max(0.0, delta_hours):.1f}h after reported loss (highly plausible)."
            elif delta_hours <= 72:
                temporal_score = 8
                time_note = f"Found {delta_hours / 24:.1f} days after reported loss."
            elif delta_hours <= 168:
                temporal_score = 6
                time_note = f"Found {delta_hours / 24:.1f} days after reported loss."
            else:
                temporal_score = 4
                time_note = f"Found {delta_hours / 24:.1f} days after reported loss."
        else:
            temporal_score = 5
            time_note = "Date/time comparison partially unavailable."

        # 4 & 5. Visual (0 - 35) & Description (0 - 30)
        lost_vision = lost_pub.get("vision_analysis") or {}
        found_vision = found_pub.get("vision_analysis") or {}

        lost_vis_tokens = _tokens(
            " ".join(
                [
                    str(lost_vision.get("object_type", "")),
                    " ".join(lost_vision.get("colors", [])),
                    " ".join(lost_vision.get("material_texture", [])),
                    " ".join(lost_vision.get("distinctive_features", [])),
                    str(lost_vision.get("summary", "")),
                ]
            )
        )
        found_vis_tokens = _tokens(
            " ".join(
                [
                    str(found_vision.get("object_type", "")),
                    " ".join(found_vision.get("colors", [])),
                    " ".join(found_vision.get("material_texture", [])),
                    " ".join(found_vision.get("distinctive_features", [])),
                    str(found_vision.get("summary", "")),
                ]
            )
        )
        vis_overlap = sorted(lost_vis_tokens & found_vis_tokens)
        vis_union = lost_vis_tokens | found_vis_tokens
        det_vis_score = (
            min(35, int(round((len(vis_overlap) / max(1, len(vis_union))) * 55)))
            if vis_union
            else 10
        )

        lost_desc_tokens = _tokens(
            f"{lost_pub.get('item_name', '')} {lost_pub.get('description', '')}"
        )
        found_desc_tokens = _tokens(
            f"{found_pub.get('item_name', '')} {found_pub.get('description', '')}"
        )
        desc_overlap = sorted(lost_desc_tokens & found_desc_tokens)
        desc_union = lost_desc_tokens | found_desc_tokens
        det_desc_score = (
            min(30, int(round((len(desc_overlap) / max(1, len(desc_union))) * 52)))
            if desc_union
            else 8
        )

        gemini_data: Optional[Dict[str, Any]] = None
        analysis_source = "deterministic_fallback"
        if self.gemini.is_configured:
            try:
                gemini_data = self.gemini.compare_records(lost_pub, found_pub)
                if gemini_data:
                    analysis_source = "gemini"
            except GeminiAPIError:
                gemini_data = None
                analysis_source = "deterministic_fallback_on_api_error"

        if gemini_data:
            visual_score = gemini_data["visual_similarity_score"]
            description_score = gemini_data["description_similarity_score"]
            visual_similarities = gemini_data["visual_similarities"] or [
                f"Shared visual traits: {', '.join(vis_overlap)}" if vis_overlap else "Evaluated by Gemini vision/text comparator."
            ]
            description_similarities = gemini_data["description_similarities"] or [
                f"Shared description terms: {', '.join(desc_overlap)}" if desc_overlap else "Evaluated semantically by Gemini."
            ]
            conflicting_evidence = list(gemini_data["conflicting_evidence"])
            summary = gemini_data["investigation_summary"]
            next_step = gemini_data["recommended_next_step"]
        else:
            visual_score = det_vis_score
            description_score = det_desc_score
            visual_similarities = (
                [f"Matching visual attributes: {', '.join(vis_overlap[:8])}"]
                if vis_overlap
                else ["No strong overlapping visual keywords detected."]
            )
            description_similarities = (
                [f"Shared description descriptors: {', '.join(desc_overlap[:8])}"]
                if desc_overlap
                else ["Limited textual overlap between item descriptions."]
            )
            conflicting_evidence = []
            summary = ""
            next_step = ""

        # Merge objective rule-based evidence & conflicts
        matching_evidence: List[str] = []
        if cat_match_note:
            matching_evidence.append(cat_match_note)
        if loc_overlap:
            matching_evidence.append(loc_note)
        if temporal_score >= 6:
            matching_evidence.append(time_note)
        if desc_overlap:
            matching_evidence.append(f"Overlapping descriptors: {', '.join(desc_overlap[:6])}")

        for conflict in (cat_conflict, loc_conflict, time_conflict):
            if conflict and conflict not in conflicting_evidence:
                conflicting_evidence.append(conflict)

        if not conflicting_evidence:
            conflicting_evidence.append("No major conflicting attributes detected.")

        total_score = max(
            0,
            min(
                100,
                visual_score
                + description_score
                + category_score
                + location_score
                + temporal_score,
            ),
        )

        if not summary:
            verdict = (
                "Strong candidate match"
                if total_score >= 70
                else ("Moderate candidate match" if total_score >= 45 else "Low-confidence candidate")
            )
            summary = (
                f"{verdict} ({total_score}%). Visual ({visual_score}/35), Description ({description_score}/30), "
                f"Category ({category_score}/15), Location ({location_score}/10), Time ({temporal_score}/10)."
            )

        if not next_step:
            if total_score >= 65:
                next_step = (
                    "Initiate Ownership Verification so the claimant answers private verification "
                    "questions before human confirmation."
                )
            elif total_score >= 40:
                next_step = (
                    "Request clearer photographs or additional distinguishing details before verification."
                )
            else:
                next_step = "Keep monitoring incoming reports; evidence is currently weak."

        return {
            "confidence_score": total_score,
            "score_breakdown": {
                "visual_similarity": visual_score,
                "description_similarity": description_score,
                "category_match": category_score,
                "location_relevance": location_score,
                "temporal_relevance": temporal_score,
            },
            "visual_similarities": visual_similarities,
            "description_similarities": description_similarities,
            "matching_evidence": matching_evidence,
            "conflicting_evidence": conflicting_evidence,
            "date_location_relevance": f"{loc_note}. {time_note}",
            "investigation_summary": summary,
            "recommended_next_step": next_step,
            "analysis_source": analysis_source,
        }


class VerificationAgent:
    """Agent C: Creates private ownership questions and evaluates claimant answers (advisory only)."""

    name = "Verification Agent"

    def __init__(self, gemini: GeminiClient) -> None:
        self.gemini = gemini

    def create_questions(
        self, lost_report: Dict[str, Any], found_report: Dict[str, Any]
    ) -> List[Dict[str, str]]:
        lost_pub = sanitize_report_public(lost_report)
        found_pub = sanitize_report_public(found_report)
        private_clue = lost_report.get("private_clue", "")
        return self.gemini.generate_verification_questions(
            lost_public=lost_pub,
            found_public=found_pub,
            private_clue=private_clue,
        )

    def evaluate_answers(
        self,
        lost_report: Dict[str, Any],
        questions: List[Dict[str, str]],
        answers: List[Dict[str, str]],
    ) -> Dict[str, Any]:
        lost_pub = sanitize_report_public(lost_report)
        private_clue = lost_report.get("private_clue", "")
        assessment = self.gemini.evaluate_verification_answers(
            lost_public=lost_pub,
            private_clue=private_clue,
            questions=questions,
            answers=answers,
        )
        assessment["requires_human_confirmation"] = True
        return assessment


class RecoveryCoordinatorAgent:
    """Agent D: Updates case status, maintains timelines, and emits notifications."""

    name = "Recovery Coordinator"

    def __init__(self, repo: BaseRepository) -> None:
        self.repo = repo

    def _emit_notification(
        self,
        event_type: str,
        title: str,
        message: str,
        match_id: str,
        is_sample: bool,
    ) -> Dict[str, Any]:
        notif = {
            "id": f"notif-{uuid.uuid4().hex[:12]}",
            "event_type": event_type,
            "title": f"[SAMPLE DEMO] {title}" if is_sample and not title.startswith("[SAMPLE") else title,
            "message": message,
            "match_id": match_id,
            "is_sample": bool(is_sample),
            "read": False,
            "created_at": utc_now_iso(),
        }
        return self.repo.save_notification(notif)

    @staticmethod
    def _append_timeline(
        match: Dict[str, Any], event: str, actor: str, details: str
    ) -> None:
        timeline = list(match.get("timeline") or [])
        timeline.append(
            {
                "timestamp": utc_now_iso(),
                "event": event,
                "actor": actor,
                "details": details,
            }
        )
        match["timeline"] = timeline
        match["updated_at"] = utc_now_iso()

    def notify_match_discovered(
        self,
        match: Dict[str, Any],
        lost_report: Dict[str, Any],
        found_report: Dict[str, Any],
    ) -> Dict[str, Any]:
        is_sample = bool(match.get("is_sample_match"))
        self._append_timeline(
            match,
            event=f"AI Match Discovered ({match['confidence_score']}%)",
            actor="Match Investigator Agent",
            details=(
                f"Evaluated {lost_report['case_ref']} vs {found_report['case_ref']} "
                f"via {match.get('analysis_source', 'engine')}."
            ),
        )
        self.repo.save_match(match)
        return self._emit_notification(
            event_type="match_discovered",
            title=f"Possible Match Discovered ({match['confidence_score']}%)",
            message=(
                f"{lost_report['case_ref']} ({lost_report['item_name']}) matched with "
                f"{found_report['case_ref']} ({found_report['item_name']})."
            ),
            match_id=match["id"],
            is_sample=is_sample,
        )

    def mark_verification_requested(self, match: Dict[str, Any]) -> Dict[str, Any]:
        if match.get("case_status") == "pending":
            validate_case_transition("pending", "verification_requested")
            match["case_status"] = "verification_requested"
        self._append_timeline(
            match,
            event="Verification Requested",
            actor="Verification Agent",
            details="Private ownership verification questions generated (private clue kept secret).",
        )
        saved = self.repo.save_match(match)
        self._emit_notification(
            event_type="verification_requested",
            title="Verification Requested",
            message=f"Ownership verification questions ready for case {match['case_code']}.",
            match_id=match["id"],
            is_sample=bool(match.get("is_sample_match")),
        )
        return saved

    def record_verification_completed(
        self, match: Dict[str, Any], assessment: Dict[str, Any]
    ) -> Dict[str, Any]:
        self._append_timeline(
            match,
            event=f"Verification Submitted (AI Advisory: {assessment['assessment'].upper()})",
            actor="Verification Agent",
            details=(
                f"Advisory score {assessment['confidence']}%. "
                "Human confirmation required before certifying ownership."
            ),
        )
        saved = self.repo.save_match(match)
        self._emit_notification(
            event_type="verification_completed",
            title="Verification Completed (Awaiting Human Confirmation)",
            message=(
                f"Case {match['case_code']} claimant answers evaluated "
                f"(advisory: {assessment['assessment']}). Human confirmation required."
            ),
            match_id=match["id"],
            is_sample=bool(match.get("is_sample_match")),
        )
        return saved

    def confirm_ownership(
        self,
        match: Dict[str, Any],
        verification: Dict[str, Any],
        reviewer_note: str,
    ) -> Dict[str, Any]:
        current_status = match.get("case_status", "pending")
        validate_case_transition(current_status, "verified")
        if not verification or verification.get("status") not in ("answers_submitted", "confirmed"):
            raise ValidationError(
                "Claimant must submit verification answers before human ownership confirmation."
            )

        match["case_status"] = "verified"
        self._append_timeline(
            match,
            event="Ownership Confirmed (Human Verified)",
            actor="Recovery Coordinator",
            details=reviewer_note or "Coordinator confirmed ownership after reviewing private answers.",
        )
        saved = self.repo.save_match(match)

        verification["human_confirmed"] = True
        verification["human_confirmation_note"] = reviewer_note
        verification["status"] = "confirmed"
        verification["updated_at"] = utc_now_iso()
        self.repo.save_verification(verification)

        self._emit_notification(
            event_type="recovery_updated",
            title="Recovery Status Updated: Ownership Verified",
            message=f"Case {match['case_code']} ownership verified by human review.",
            match_id=match["id"],
            is_sample=bool(match.get("is_sample_match")),
        )
        return saved

    def reject_verification(
        self,
        match: Dict[str, Any],
        verification: Dict[str, Any],
        reviewer_note: str,
    ) -> Dict[str, Any]:
        current_status = match.get("case_status", "pending")
        validate_case_transition(current_status, "pending")
        match["case_status"] = "pending"
        self._append_timeline(
            match,
            event="Verification Rejected (Case Reopened)",
            actor="Recovery Coordinator",
            details=reviewer_note or "Claim rejected after human review; case reopened.",
        )
        saved = self.repo.save_match(match)

        verification["human_confirmed"] = False
        verification["human_confirmation_note"] = reviewer_note
        verification["status"] = "rejected"
        verification["updated_at"] = utc_now_iso()
        self.repo.save_verification(verification)

        self._emit_notification(
            event_type="recovery_updated",
            title="Recovery Status Updated: Claim Rejected",
            message=f"Case {match['case_code']} verification rejected; case reopened.",
            match_id=match["id"],
            is_sample=bool(match.get("is_sample_match")),
        )
        return saved

    def mark_recovered(self, match: Dict[str, Any], handoff_note: str) -> Dict[str, Any]:
        current_status = match.get("case_status", "pending")
        validate_case_transition(current_status, "recovered")

        match["case_status"] = "recovered"
        self._append_timeline(
            match,
            event="Item Recovered & Case Closed",
            actor="Recovery Coordinator",
            details=handoff_note or "Item successfully returned to verified owner.",
        )
        saved = self.repo.save_match(match)

        for r_id in (match.get("lost_report_id"), match.get("found_report_id")):
            report = self.repo.get_report(r_id)
            if report:
                report["status"] = "recovered"
                report["updated_at"] = utc_now_iso()
                self.repo.save_report(report)

        self._emit_notification(
            event_type="recovery_updated",
            title="Recovery Status Updated: Item Recovered",
            message=f"Case {match['case_code']} marked as recovered.",
            match_id=match["id"],
            is_sample=bool(match.get("is_sample_match")),
        )
        return saved


class DetectiveWorkflow:
    """Coordinates Agents A, B, C, and D across the full Lost & Found lifecycle."""

    def __init__(
        self,
        repo: BaseRepository,
        storage: ImageStorageService,
        gemini: GeminiClient,
    ) -> None:
        self.repo = repo
        self.storage = storage
        self.gemini = gemini
        self.vision_agent = VisionAnalystAgent(gemini=gemini, storage=storage)
        self.match_agent = MatchInvestigatorAgent(gemini=gemini)
        self.verification_agent = VerificationAgent(gemini=gemini)
        self.coordinator = RecoveryCoordinatorAgent(repo=repo)

    def create_report(
        self,
        report_type: str,
        item_name: str,
        category: str,
        description: str,
        event_datetime: str,
        location: str,
        private_clue: str = "",
        image_data: Optional[Tuple[bytes, str, str]] = None,
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        report_id = f"rep-{uuid.uuid4().hex[:12]}"
        prefix = "TRC-L" if report_type == "lost" else "TRC-F"
        case_ref = f"{prefix}-{uuid.uuid4().hex[:4].upper()}"

        image_filename: Optional[str] = None
        image_mime: Optional[str] = None
        if image_data is not None:
            raw_bytes, canonical_mime, safe_filename = image_data
            self.storage.save_image(safe_filename, raw_bytes, canonical_mime)
            image_filename = safe_filename
            image_mime = canonical_mime

        report = {
            "id": report_id,
            "case_ref": case_ref,
            "report_type": report_type,
            "item_name": item_name,
            "category": category,
            "description": description,
            "event_datetime": event_datetime,
            "location": location,
            "image_filename": image_filename,
            "image_mime": image_mime,
            "vision_analysis": None,
            "private_clue": private_clue if report_type == "lost" else "",
            "is_sample": False,
            "status": "open",
            "created_at": now,
            "updated_at": now,
        }

        # Agent A: Vision Analyst runs immediately
        self.vision_agent.analyze(report)
        saved = self.repo.save_report(report)

        # Agent B + D: Automatically check candidate matches against genuine records
        self._auto_scan_for_report(saved)
        return self.repo.get_report(saved["id"]) or saved

    def _upsert_match(
        self,
        lost_report: Dict[str, Any],
        found_report: Dict[str, Any],
        score_data: Dict[str, Any],
        notify_if_new: bool = True,
        record_reinvestigation: bool = False,
    ) -> Tuple[Dict[str, Any], bool]:
        existing = self.repo.find_match_by_pair(lost_report["id"], found_report["id"])
        is_sample = bool(lost_report.get("is_sample") or found_report.get("is_sample"))
        now = utc_now_iso()

        if existing:
            prev_score = existing.get("confidence_score")
            existing.update(score_data)
            existing["is_sample_match"] = is_sample
            existing["updated_at"] = now
            if record_reinvestigation or prev_score != score_data["confidence_score"]:
                self.coordinator._append_timeline(
                    existing,
                    event=f"Re-Investigated ({score_data['confidence_score']}%)",
                    actor="Match Investigator Agent",
                    details="Updated evidence breakdown via AI Detective.",
                )
            saved = self.repo.save_match(existing)
            return saved, False

        match = {
            "id": f"match-{uuid.uuid4().hex[:12]}",
            "case_code": f"CASE-{uuid.uuid4().hex[:5].upper()}",
            "lost_report_id": lost_report["id"],
            "found_report_id": found_report["id"],
            "is_sample_match": is_sample,
            "case_status": "pending",
            "timeline": [
                {
                    "timestamp": lost_report.get("created_at", now),
                    "event": "Lost Report Registered",
                    "actor": "Reporter",
                    "details": f"{lost_report['case_ref']}: {lost_report['item_name']}",
                },
                {
                    "timestamp": found_report.get("created_at", now),
                    "event": "Found Report Registered",
                    "actor": "Finder",
                    "details": f"{found_report['case_ref']}: {found_report['item_name']}",
                },
            ],
            "created_at": now,
            "updated_at": now,
            **score_data,
        }
        saved = self.repo.save_match(match)

        for rep in (lost_report, found_report):
            if rep.get("status") == "open":
                rep["status"] = "matched"
                rep["updated_at"] = now
                self.repo.save_report(rep)

        if notify_if_new:
            self.coordinator.notify_match_discovered(saved, lost_report, found_report)
            saved = self.repo.get_match(saved["id"]) or saved

        return saved, True

    def _auto_scan_for_report(self, target_report: Dict[str, Any]) -> List[Dict[str, Any]]:
        opposite = "found" if target_report["report_type"] == "lost" else "lost"
        candidates = [
            r
            for r in self.repo.list_reports(opposite)
            if r.get("status") != "recovered"
            # Never auto-match genuine reports with sample demo records!
            and bool(r.get("is_sample")) == bool(target_report.get("is_sample"))
        ]
        created_matches: List[Dict[str, Any]] = []
        for cand in candidates:
            lost_r, found_r = (
                (target_report, cand)
                if target_report["report_type"] == "lost"
                else (cand, target_report)
            )
            score_data = self.match_agent.score_pair(lost_r, found_r)
            if score_data["confidence_score"] >= 45:
                saved, _ = self._upsert_match(lost_r, found_r, score_data, notify_if_new=True)
                created_matches.append(saved)
        return created_matches

    def run_ai_detective(
        self, report_id: Optional[str] = None, include_samples: bool = True
    ) -> Dict[str, Any]:
        """Run coordinated Vision Analyst + Match Investigator + Recovery Coordinator."""
        reports = self.repo.list_reports()
        # Agent A: ensure vision analysis exists on relevant reports
        analyzed_count = 0
        for rep in reports:
            if report_id and rep["id"] != report_id:
                continue
            if not rep.get("vision_analysis"):
                self.vision_agent.analyze(rep)
                rep["updated_at"] = utc_now_iso()
                self.repo.save_report(rep)
                analyzed_count += 1

        if report_id:
            target = self.repo.get_report(report_id)
            if not target:
                raise ValidationError(f"Report '{report_id}' not found.")
            opposite = "found" if target["report_type"] == "lost" else "lost"
            lost_pool = [target] if target["report_type"] == "lost" else [
                r for r in self.repo.list_reports(opposite)
                if bool(r.get("is_sample")) == bool(target.get("is_sample"))
            ]
            found_pool = [target] if target["report_type"] == "found" else [
                r for r in self.repo.list_reports(opposite)
                if bool(r.get("is_sample")) == bool(target.get("is_sample"))
            ]
        else:
            lost_pool = [
                r for r in self.repo.list_reports("lost")
                if include_samples or not r.get("is_sample")
            ]
            found_pool = [
                r for r in self.repo.list_reports("found")
                if include_samples or not r.get("is_sample")
            ]

        evaluated_pairs = 0
        matches_found: List[Dict[str, Any]] = []
        for lost_r in lost_pool:
            for found_r in found_pool:
                # Never mix genuine user reports with sample demo records in automated detective sweeps
                if bool(lost_r.get("is_sample")) != bool(found_r.get("is_sample")):
                    continue
                if lost_r.get("status") == "recovered" or found_r.get("status") == "recovered":
                    continue
                evaluated_pairs += 1
                score_data = self.match_agent.score_pair(lost_r, found_r)
                if score_data["confidence_score"] >= 40:
                    saved, _ = self._upsert_match(
                        lost_r,
                        found_r,
                        score_data,
                        notify_if_new=(score_data["confidence_score"] >= 50),
                    )
                    matches_found.append(saved)

        matches_found.sort(key=lambda m: m.get("confidence_score", 0), reverse=True)
        return {
            "vision_analyzed": analyzed_count,
            "pairs_evaluated": evaluated_pairs,
            "matches": matches_found,
        }

    def investigate_match(self, report_a_id: str, report_b_id: str) -> Dict[str, Any]:
        """Detective Mode: interactive deep investigation between any two selected reports."""
        if not report_a_id or not report_b_id or report_a_id == report_b_id:
            raise ValidationError("Select two distinct reports to investigate.")

        rep_a = self.repo.get_report(report_a_id)
        rep_b = self.repo.get_report(report_b_id)
        if not rep_a or not rep_b:
            raise ValidationError("One or both selected reports could not be found.")

        if rep_a["report_type"] == rep_b["report_type"]:
            raise ValidationError(
                "Detective Mode compares one Lost report against one Found report."
            )

        lost_r, found_r = (
            (rep_a, rep_b) if rep_a["report_type"] == "lost" else (rep_b, rep_a)
        )

        # Agent A: ensure fresh vision analysis on both records
        if not lost_r.get("vision_analysis"):
            self.vision_agent.analyze(lost_r)
            self.repo.save_report(lost_r)
        if not found_r.get("vision_analysis"):
            self.vision_agent.analyze(found_r)
            self.repo.save_report(found_r)

        # Agent B: score & compare
        score_data = self.match_agent.score_pair(lost_r, found_r)

        # Persist investigation match + Agent D notification if promising
        saved_match, _ = self._upsert_match(
            lost_r,
            found_r,
            score_data,
            notify_if_new=(score_data["confidence_score"] >= 50),
            record_reinvestigation=True,
        )
        return saved_match

    def request_verification(self, match_id: str) -> Dict[str, Any]:
        match = self.repo.get_match(match_id)
        if not match:
            raise ValidationError("Match record not found.")
        if match.get("case_status") == "recovered":
            raise ValidationError("Cannot verify an already recovered case.")

        existing = self.repo.get_verification_by_match(match_id)
        if existing:
            return existing

        lost_r = self.repo.get_report(match["lost_report_id"])
        found_r = self.repo.get_report(match["found_report_id"])
        if not lost_r or not found_r:
            raise ValidationError("Associated lost or found report is missing.")

        questions = self.verification_agent.create_questions(lost_r, found_r)
        now = utc_now_iso()
        verification = {
            "id": f"ver-{uuid.uuid4().hex[:12]}",
            "match_id": match_id,
            "lost_report_id": lost_r["id"],
            "found_report_id": found_r["id"],
            "questions": questions,
            "submitted_answers": [],
            "ai_assessment": None,
            "human_confirmed": False,
            "human_confirmation_note": "",
            "status": "questions_generated",
            "created_at": now,
            "updated_at": now,
        }
        saved = self.repo.save_verification(verification)
        self.coordinator.mark_verification_requested(match)
        return saved

    def submit_verification_answers(
        self, match_id: str, answers: List[Dict[str, str]]
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        match = self.repo.get_match(match_id)
        if not match:
            raise ValidationError("Match record not found.")
        if match.get("case_status") in ("verified", "recovered"):
            raise ValidationError(f"Case is already '{match['case_status']}'.")

        verification = self.repo.get_verification_by_match(match_id)
        if not verification:
            verification = self.request_verification(match_id)

        lost_r = self.repo.get_report(match["lost_report_id"])
        if not lost_r:
            raise ValidationError("Lost report not found.")

        assessment = self.verification_agent.evaluate_answers(
            lost_report=lost_r,
            questions=verification["questions"],
            answers=answers,
        )
        verification["submitted_answers"] = answers
        verification["ai_assessment"] = assessment
        verification["status"] = "answers_submitted"
        verification["human_confirmed"] = False
        verification["updated_at"] = utc_now_iso()
        saved_ver = self.repo.save_verification(verification)

        updated_match = self.coordinator.record_verification_completed(match, assessment)
        return saved_ver, updated_match

    def confirm_ownership(self, match_id: str, reviewer_note: str = "") -> Dict[str, Any]:
        match = self.repo.get_match(match_id)
        if not match:
            raise ValidationError("Match record not found.")
        verification = self.repo.get_verification_by_match(match_id)
        if not verification:
            raise ValidationError("Verification workflow must be completed before confirmation.")
        return self.coordinator.confirm_ownership(match, verification, reviewer_note)

    def reject_verification(self, match_id: str, reviewer_note: str = "") -> Dict[str, Any]:
        match = self.repo.get_match(match_id)
        if not match:
            raise ValidationError("Match record not found.")
        verification = self.repo.get_verification_by_match(match_id)
        if not verification:
            raise ValidationError("Verification workflow not found for this match.")
        return self.coordinator.reject_verification(match, verification, reviewer_note)

    def mark_recovered(self, match_id: str, handoff_note: str = "") -> Dict[str, Any]:
        match = self.repo.get_match(match_id)
        if not match:
            raise ValidationError("Match record not found.")
        return self.coordinator.mark_recovered(match, handoff_note)
