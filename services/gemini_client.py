"""Google Gemini API client for multimodal vision, match reasoning, and verification."""

import json
import re
from typing import Any, Dict, List, Optional


class GeminiAPIError(RuntimeError):
    """Raised when the Google Gemini API fails or returns an invalid payload."""


_COLOR_KEYWORDS = (
    "black", "white", "grey", "gray", "silver", "gold", "blue", "navy",
    "midnight blue", "red", "crimson", "green", "olive", "yellow", "orange",
    "purple", "pink", "brown", "tan", "beige", "gunmetal", "titanium",
)

_MATERIAL_KEYWORDS = (
    "leather", "metal", "aluminum", "aluminium", "plastic", "fabric", "canvas",
    "nylon", "glass", "steel", "titanium", "silicone", "rubber", "wood", "matte",
)


def _extract_json_object(raw_text: str) -> Dict[str, Any]:
    """Parse JSON from a Gemini text response, stripping markdown code fences if present."""
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            raise GeminiAPIError(f"Gemini returned non-JSON output: {exc}") from exc
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError as exc2:
            raise GeminiAPIError(f"Gemini returned malformed JSON: {exc2}") from exc2
    if not isinstance(parsed, dict):
        raise GeminiAPIError("Gemini response JSON must be an object.")
    return parsed


def _extract_keywords(text: str, candidates: tuple) -> List[str]:
    lower = (text or "").lower()
    return [kw for kw in candidates if kw in lower]


def _tokenize(text: str) -> List[str]:
    stop = {
        "the", "and", "for", "with", "that", "this", "from", "near", "into",
        "was", "were", "are", "has", "have", "had", "lost", "found", "item",
        "very", "some", "inside", "around", "after", "before", "under",
    }
    tokens = re.findall(r"[a-z0-9]{3,}", (text or "").lower())
    return [t for t in tokens if t not in stop]


class GeminiClient:
    """Wrapper around Google GenAI SDK with transparent deterministic fallback when unconfigured."""

    def __init__(
        self,
        api_key: str = "",
        model: str = "gemini-2.5-flash",
        sdk_client: Optional[object] = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.model = model
        self._sdk_client = sdk_client

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key or self._sdk_client is not None)

    def _get_client(self):
        if self._sdk_client is not None:
            return self._sdk_client
        if not self.api_key:
            raise GeminiAPIError("GEMINI_API_KEY is not configured.")
        try:
            from google import genai  # type: ignore

            self._sdk_client = genai.Client(api_key=self.api_key)
            return self._sdk_client
        except Exception as exc:
            raise GeminiAPIError(f"Unable to initialize Google GenAI SDK: {exc}") from exc

    def _generate_json(self, contents: Any) -> Dict[str, Any]:
        client = self._get_client()
        try:
            from google.genai import types  # type: ignore

            config = types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.2,
            )
            response = client.models.generate_content(
                model=self.model,
                contents=contents,
                config=config,
            )
        except ImportError:
            # Support mocked/lightweight client objects in tests without google.genai.types
            try:
                response = client.models.generate_content(
                    model=self.model,
                    contents=contents,
                )
            except Exception as exc:
                raise GeminiAPIError(f"Gemini API call failed: {exc}") from exc
        except Exception as exc:
            raise GeminiAPIError(f"Gemini API call failed: {exc}") from exc

        text = getattr(response, "text", None)
        if not text:
            raise GeminiAPIError("Gemini API returned an empty response.")
        return _extract_json_object(text)

    def analyze_image(
        self,
        image_bytes: Optional[bytes],
        mime_type: Optional[str],
        item_name: str,
        category: str,
        description: str,
    ) -> Dict[str, Any]:
        """Extract visual characteristics using Gemini multimodal vision or text fallback."""
        if image_bytes and self.is_configured:
            prompt = (
                "You are the Vision Analyst agent for TRACEIT AI (Lost & Found Detective). "
                "Inspect the uploaded photograph alongside the reporter's text and return ONLY a JSON object with keys: "
                "object_type (string), colors (list of strings), material_texture (list of strings), "
                "brand_or_model_cues (list of strings), distinctive_features (list of strings), "
                "condition (string), summary (concise 1-2 sentence visual summary). "
                f"Reporter item name: {item_name}. Category: {category}. Description: {description}."
            )
            try:
                from google.genai import types  # type: ignore

                image_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type or "image/jpeg")
                contents = [prompt, image_part]
            except ImportError:
                contents = [prompt, {"mime_type": mime_type or "image/jpeg", "data": image_bytes}]

            result = self._generate_json(contents)
            return {
                "object_type": str(result.get("object_type") or item_name),
                "colors": [str(x) for x in (result.get("colors") or [])][:8],
                "material_texture": [str(x) for x in (result.get("material_texture") or [])][:6],
                "brand_or_model_cues": [str(x) for x in (result.get("brand_or_model_cues") or [])][:5],
                "distinctive_features": [str(x) for x in (result.get("distinctive_features") or [])][:8],
                "condition": str(result.get("condition") or "Observed in photograph"),
                "summary": str(result.get("summary") or "Visual characteristics extracted by Gemini."),
                "has_image": bool(image_bytes),
                "source": "gemini",
            }

        combined = f"{item_name} {description}"
        colors = _extract_keywords(combined, _COLOR_KEYWORDS)
        materials = _extract_keywords(combined, _MATERIAL_KEYWORDS)
        tokens = _tokenize(description)[:6]
        return {
            "object_type": item_name,
            "colors": colors or ["unspecified"],
            "material_texture": materials or ["unspecified"],
            "brand_or_model_cues": [],
            "distinctive_features": tokens,
            "condition": "Photo analyzed locally" if image_bytes else "Text-only report (no photo)",
            "summary": (
                f"Extracted attributes for {category} item '{item_name}': "
                f"colors={', '.join(colors) if colors else 'unspecified'}, "
                f"materials={', '.join(materials) if materials else 'unspecified'}."
            ),
            "has_image": bool(image_bytes),
            "source": "deterministic_fallback",
        }

    def compare_records(
        self,
        lost_public: Dict[str, Any],
        found_public: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """Run Gemini semantic & visual comparison between a lost and found record."""
        if not self.is_configured:
            return None

        prompt = (
            "You are the Match Investigator agent for TRACEIT AI. Compare these two Lost & Found records "
            "(private clues are intentionally excluded) and return ONLY a JSON object with keys: "
            "visual_similarity_score (integer 0-35), description_similarity_score (integer 0-30), "
            "visual_similarities (list of strings), description_similarities (list of strings), "
            "conflicting_evidence (list of strings), investigation_summary (string), "
            "recommended_next_step (string).\n\n"
            f"LOST RECORD: {json.dumps(lost_public, default=str)}\n\n"
            f"FOUND RECORD: {json.dumps(found_public, default=str)}"
        )
        result = self._generate_json(prompt)
        return {
            "visual_similarity_score": max(0, min(35, int(result.get("visual_similarity_score", 0)))),
            "description_similarity_score": max(
                0, min(30, int(result.get("description_similarity_score", 0)))
            ),
            "visual_similarities": [str(x) for x in (result.get("visual_similarities") or [])][:6],
            "description_similarities": [
                str(x) for x in (result.get("description_similarities") or [])
            ][:6],
            "conflicting_evidence": [str(x) for x in (result.get("conflicting_evidence") or [])][:6],
            "investigation_summary": str(result.get("investigation_summary") or ""),
            "recommended_next_step": str(result.get("recommended_next_step") or ""),
            "source": "gemini",
        }

    def generate_verification_questions(
        self,
        lost_public: Dict[str, Any],
        found_public: Dict[str, Any],
        private_clue: str,
    ) -> List[Dict[str, str]]:
        """Generate private verification questions without exposing the private clue."""
        if self.is_configured:
            prompt = (
                "You are the Verification Agent for TRACEIT AI. Generate 3 specific ownership verification "
                "questions for a claimant trying to prove they own the lost item. CRITICAL SECURITY RULE: "
                "NEVER reveal, quote, or hint directly at the answer from the private clue inside any question. "
                "Return ONLY JSON: {\"questions\": [{\"id\": \"q1\", \"question\": \"...\", \"focus\": \"...\"}]}.\n\n"
                f"LOST ITEM (PUBLIC): {json.dumps(lost_public, default=str)}\n"
                f"FOUND ITEM (PUBLIC): {json.dumps(found_public, default=str)}\n"
                f"PRIVATE OWNERSHIP CLUE (SECRET - DO NOT REVEAL): {private_clue or 'None provided'}"
            )
            result = self._generate_json(prompt)
            raw_questions = result.get("questions") or []
            sanitized: List[Dict[str, str]] = []
            clue_lower = (private_clue or "").strip().lower()
            for idx, item in enumerate(raw_questions[:3], start=1):
                q_text = str(item.get("question") or "").strip()
                if not q_text:
                    continue
                if clue_lower and len(clue_lower) > 5 and clue_lower in q_text.lower():
                    q_text = (
                        "Describe any hidden item, marking, or personal identifier kept inside "
                        "or on the item that is not visible from the outside."
                    )
                sanitized.append(
                    {
                        "id": f"q{idx}",
                        "question": q_text,
                        "focus": str(item.get("focus") or "Ownership detail"),
                    }
                )
            if sanitized:
                return sanitized

        # Deterministic fallback questions (never leak private_clue!)
        questions = [
            {
                "id": "q1",
                "question": (
                    f"What unique internal contents, hidden marks, serial digits, or custom items "
                    f"would confirm this {lost_public.get('category', 'item')} belongs to you?"
                ),
                "focus": "Private ownership clue",
            },
            {
                "id": "q2",
                "question": (
                    "Describe the exact sub-location and approximate time window when you last had the item."
                ),
                "focus": "Circumstances of loss",
            },
            {
                "id": "q3",
                "question": (
                    f"Are there any small scratches, accessories, or wear marks on the "
                    f"{lost_public.get('item_name', 'item')} not mentioned in the public listing?"
                ),
                "focus": "Physical condition & accessories",
            },
        ]
        return questions

    def evaluate_verification_answers(
        self,
        lost_public: Dict[str, Any],
        private_clue: str,
        questions: List[Dict[str, str]],
        answers: List[Dict[str, str]],
    ) -> Dict[str, Any]:
        """Compare claimant answers against private ownership clue. Advisory only."""
        if self.is_configured:
            prompt = (
                "You are the Verification Agent for TRACEIT AI. Compare the claimant's verification answers "
                "against the owner's private clue and lost report details. Remember: AI alone NEVER certifies "
                "ownership; your output is strictly advisory for human review. "
                "Return ONLY JSON with keys: assessment ('passed'|'needs_review'|'failed'), "
                "confidence (integer 0-100), reasoning (string), matched_points (list of strings), "
                "discrepancies (list of strings).\n\n"
                f"LOST ITEM: {json.dumps(lost_public, default=str)}\n"
                f"PRIVATE CLUE: {private_clue or 'None provided'}\n"
                f"QUESTIONS: {json.dumps(questions)}\n"
                f"CLAIMANT ANSWERS: {json.dumps(answers)}"
            )
            result = self._generate_json(prompt)
            assessment = str(result.get("assessment") or "needs_review").lower()
            if assessment not in ("passed", "needs_review", "failed"):
                assessment = "needs_review"
            return {
                "assessment": assessment,
                "confidence": max(0, min(100, int(result.get("confidence", 50)))),
                "reasoning": str(result.get("reasoning") or "Advisory evaluation completed."),
                "matched_points": [str(x) for x in (result.get("matched_points") or [])][:5],
                "discrepancies": [str(x) for x in (result.get("discrepancies") or [])][:5],
                "requires_human_confirmation": True,
                "source": "gemini",
            }

        # Transparent deterministic evaluation against private clue & report tokens
        answer_text = " ".join(str(a.get("answer", "")) for a in answers).lower()
        answer_tokens = set(_tokenize(answer_text))
        clue_tokens = set(_tokenize(private_clue or ""))
        report_tokens = set(
            _tokenize(f"{lost_public.get('location', '')} {lost_public.get('description', '')}")
        )

        matched_points: List[str] = []
        discrepancies: List[str] = []

        if clue_tokens:
            clue_overlap = sorted(clue_tokens & answer_tokens)
            ratio = len(clue_overlap) / max(1, len(clue_tokens))
            if clue_overlap:
                matched_points.append(
                    f"Matched {len(clue_overlap)}/{len(clue_tokens)} private-clue concept(s)."
                )
            else:
                discrepancies.append("Claimant answers did not reference key elements of the private clue.")
        else:
            ratio = 0.0

        context_overlap = sorted(report_tokens & answer_tokens)
        if context_overlap:
            matched_points.append(
                f"Context alignment across {len(context_overlap)} report attribute(s)."
            )

        if clue_tokens:
            score = int(round(min(100, ratio * 75 + min(25, len(context_overlap) * 6))))
        else:
            score = int(round(min(85, len(context_overlap) * 14)))

        if score >= 60 and len(answer_text.strip()) >= 12:
            assessment = "passed"
            reasoning = (
                "Claimant answers align strongly with the hidden private clue and incident context. "
                "Recommended for final human confirmation."
            )
        elif score >= 30 and len(answer_text.strip()) >= 8:
            assessment = "needs_review"
            reasoning = (
                "Partial alignment detected. Manual human verification against physical item is advised."
            )
        else:
            assessment = "failed"
            reasoning = (
                "Insufficient match with the private ownership clue or incident details. "
                "Do not release item without further proof."
            )

        return {
            "assessment": assessment,
            "confidence": score,
            "reasoning": reasoning,
            "matched_points": matched_points,
            "discrepancies": discrepancies,
            "requires_human_confirmation": True,
            "source": "deterministic_fallback",
        }
