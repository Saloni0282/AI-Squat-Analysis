from __future__ import annotations
import json
from typing import Dict, List, Tuple
import httpx

from .config import GEMINI_API_KEY, GEMINI_MODEL
from .models import AssessmentSummary, Finding, QualityReport


def build_summary(
    findings: List[Finding],
    reps_count: int,
    quality: QualityReport,
    skill_version: str,
    skill_md_excerpt: str = "",
) -> AssessmentSummary:
    """
    Build an executive summary and priority actions.
    Uses Gemini API when GEMINI_API_KEY is configured (strictly grounded, never altering
    deterministic verdicts). Falls back cleanly to deterministic prose otherwise.
    """
    meets = sum(1 for f in findings if f.result == "meets_standard")
    dnm = sum(1 for f in findings if f.result == "does_not_meet_standard")
    ca = sum(1 for f in findings if f.result == "cannot_assess")

    sv_findings = [f for f in findings if f.view_assessability in ("side_view", "partial_side_view") and f.scope == "rep"]
    sv_meets = sum(1 for f in sv_findings if f.result == "meets_standard")
    sv_dnm = sum(1 for f in sv_findings if f.result == "does_not_meet_standard")
    sv_ca = sum(1 for f in sv_findings if f.result == "cannot_assess")

    headline, narrative, actions = _deterministic_summary(
        findings, reps_count, quality, sv_meets, sv_dnm, sv_ca
    )
    mode = "deterministic_local"

    if GEMINI_API_KEY:
        try:
            llm_out = _call_gemini_summary(findings, quality, skill_md_excerpt)
            if llm_out:
                headline, narrative, actions = llm_out
                mode = "gemini_grounded"
        except Exception:
            # Never break user experience if optional LLM fails/times out
            mode = "deterministic_local"

    return AssessmentSummary(
        overall_headline=headline,
        overall_narrative=narrative,
        reps_detected=reps_count,
        meets_count=meets,
        does_not_meet_count=dnm,
        cannot_assess_count=ca,
        side_view_meets_count=sv_meets,
        side_view_does_not_meet_count=sv_dnm,
        side_view_cannot_assess_count=sv_ca,
        priority_actions=actions[:4],
        coaching_mode=mode,  # type: ignore[arg-type]
        skill_version=skill_version,
    )


def _deterministic_summary(
    findings: List[Finding],
    reps_count: int,
    quality: QualityReport,
    sv_meets: int,
    sv_dnm: int,
    sv_ca: int,
) -> Tuple[str, str, List[str]]:
    if reps_count == 0:
        headline = "Could not detect a complete squat repetition"
        narrative = (
            "The video did not yield enough clear vertical hip travel to segment a squat rep. "
            "No form verdict was invented. Check the framing tips below and re-upload a steady side-view clip."
        )
        return headline, narrative, [
            "Film from a steady 90° side profile with head, hips, knees, and feet fully in frame.",
            "Keep lighting bright and avoid placing rack uprights directly between the camera and your hip.",
        ]

    if quality.overall_rating == "poor":
        headline = f"{reps_count} rep(s) detected, but video quality limited assessment"
    elif sv_dnm == 0 and sv_meets > 0:
        headline = f"Strong side-view execution across {reps_count} rep(s) ({sv_meets} met, {sv_ca} side-view unverifiable)"
    else:
        headline = f"{reps_count} rep(s) analyzed (side-view): {sv_meets} met · {sv_dnm} need attention · {sv_ca} cannot assess"

    # Group failing rules to synthesize prioritized document-grounded actions
    dnm_by_rule: Dict[str, List[Finding]] = {}
    for f in findings:
        if f.result == "does_not_meet_standard" and f.scope == "rep":
            dnm_by_rule.setdefault(f.rule_id, []).append(f)

    actions: List[str] = []
    for _, items in sorted(dnm_by_rule.items(), key=lambda kv: -len(kv[1])):
        sample = items[0]
        pages = ", ".join(str(p) for p in sample.source_reference_pages[:3])
        rep_list = ", ".join(str(x.rep_index) for x in items if x.rep_index is not None)
        actions.append(
            f"{sample.rule_name} (rep {rep_list}, ref p. {pages}): {sample.actionable_feedback}"
        )

    if quality.barbell_tracking_status in ("not_found", "low_confidence"):
        actions.append(
            "Barbell tracking had low confidence — click the barbell plate center directly on the video player to re-track bar path and midfoot alignment."
        )
    if not actions:
        actions.append(
            "All assessable side-view checks met the current skill criteria. Record a front/rear 45° angle next to check knees-out, stance width, toe angle, and grip symmetry (ref pp. 19–20, 27–28, 35)."
        )

    parts = [
        f"Evaluated {reps_count} repetition(s) against the standalone low-bar squat skill (reference pages 1–35).",
        f"Side-view quality rated '{quality.overall_rating}' (side-view score {quality.side_view_score:.0%}, pose coverage {quality.pose_good_frame_ratio:.0%}, bar tracking '{quality.barbell_tracking_status}' at {quality.barbell_coverage_ratio:.0%}).",
    ]
    if quality.warnings:
        parts.append("Key caveats: " + " ".join(quality.warnings[:2]))
    return headline, " ".join(parts), actions


def _call_gemini_summary(
    findings: List[Finding],
    quality: QualityReport,
    skill_md_excerpt: str,
) -> Tuple[str, str, List[str]] | None:
    compact_findings = [
        {
            "rep": f.rep_index,
            "scope": f.scope,
            "rule": f.rule_name,
            "result": f.result,
            "ref_pages": f.source_reference_pages,
            "measurement": f.measurement_text,
            "explanation": f.explanation,
            "feedback": f.actionable_feedback,
        }
        for f in findings
    ]
    prompt = (
        "You are summarizing an AI squat assessment strictly grounded in the provided rule-engine JSON.\n"
        "RULES:\n"
        "1. Do NOT change any result (meets_standard / does_not_meet_standard / cannot_assess).\n"
        "2. Do NOT invent numeric thresholds or cite advice not present in the findings/skill.\n"
        "3. Cite reference pages as 'ref p. X' for every coaching action.\n"
        "4. Return strictly valid JSON with keys: headline (string), narrative (2-3 sentences), priority_actions (array of 2-4 concise strings).\n\n"
        f"QUALITY REPORT:\n{json.dumps(quality.model_dump())}\n\n"
        f"FINDINGS:\n{json.dumps(compact_findings)}\n\n"
        f"SKILL EXCERPT:\n{skill_md_excerpt[:1800]}"
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }
    with httpx.Client(timeout=12.0) as client:
        resp = client.post(url, params={"key": GEMINI_API_KEY}, json=payload)
        resp.raise_for_status()
        data = resp.json()
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    parsed = json.loads(text)
    headline = str(parsed["headline"]).strip()
    narrative = str(parsed["narrative"]).strip()
    actions = [str(a).strip() for a in parsed.get("priority_actions", []) if str(a).strip()]
    if not headline or not narrative:
        return None
    return headline, narrative, actions
