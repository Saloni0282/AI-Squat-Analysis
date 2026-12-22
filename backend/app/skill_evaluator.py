from __future__ import annotations
from typing import Any, Dict, List
from .models import Finding, QualityReport, RepMetrics, RuleResult, VideoMetadata


def _conf_from_source(source: str, extra_warning: bool = False) -> str:
    if source == "missing":
        return "unavailable"
    if source == "estimated" or extra_warning:
        return "low"
    return "high"


def evaluate_against_skill(
    skill: Dict[str, Any],
    meta: VideoMetadata,
    quality: QualityReport,
    reps: List[RepMetrics],
) -> List[Finding]:
    """
    Evaluate every enabled rule in skills/squat_rules.yaml against measured rep kinematics.
    Never invents rules outside the loaded skill YAML.
    """
    findings: List[Finding] = []
    rules = skill.get("rules", [])

    for rule in rules:
        if not rule.get("enabled", True):
            continue

        rule_id = rule["id"]
        rule_name = rule["name"]
        category = rule.get("category", "movement")
        view_acc = rule.get("view_assessability", "side_view")
        src = rule.get("source", {})
        ref_pages = src.get("reference_pages", [])
        pdf_pages = src.get("pdf_pages", [p + 3 for p in ref_pages])
        sections = src.get("sections", [])
        doc_std = rule.get("document_standard", "").strip()
        eval_cfg = rule.get("evaluation", {})
        eval_type = eval_cfg.get("type", "not_side_view")
        tol_src = eval_cfg.get("tolerance_source", "not_applicable")
        coaching = rule.get("coaching", {})
        unc_default = coaching.get("uncertainty_note", "").strip()

        # Set-level rules that cannot be judged automatically from a side-view video
        if eval_type in ("not_side_view", "always_cannot_assess_auto"):
            findings.append(
                Finding(
                    id=f"set_{rule_id}",
                    scope="set",
                    rep_index=None,
                    rule_id=rule_id,
                    rule_name=rule_name,
                    category=category,
                    view_assessability=view_acc,
                    result="cannot_assess",
                    source_reference_pages=ref_pages,
                    source_pdf_pages=pdf_pages,
                    source_sections=sections,
                    document_standard=doc_std,
                    tolerance_source="not_applicable",
                    measurement_text="Not assessable from side-view video" if eval_type == "not_side_view" else "Requires manual/multi-angle inspection",
                    explanation=eval_cfg.get("reason_template") or rule.get("side_view_note", "Outside side-view geometry."),
                    actionable_feedback=coaching.get("cannot_assess", "Record an additional camera angle to verify this standard.").strip(),
                    uncertainty_note=unc_default or rule.get("side_view_note", "").strip(),
                    confidence_label="unavailable",
                )
            )
            continue

        # If no reps were detected, emit one honest cannot_assess finding per side-view rule
        if not reps:
            findings.append(
                Finding(
                    id=f"set_{rule_id}_norep",
                    scope="set",
                    rep_index=None,
                    rule_id=rule_id,
                    rule_name=rule_name,
                    category=category,
                    view_assessability=view_acc,
                    result="cannot_assess",
                    source_reference_pages=ref_pages,
                    source_pdf_pages=pdf_pages,
                    source_sections=sections,
                    document_standard=doc_std,
                    tolerance_source=tol_src if tol_src in ("prototype_heuristic", "document_explicit") else "not_applicable",
                    measurement_text="No repetition detected",
                    explanation="Could not evaluate because no complete squat repetition was segmented from the video.",
                    actionable_feedback=coaching.get("cannot_assess", "Re-record with the full body visible and steady camera.").strip(),
                    uncertainty_note=" ".join(quality.warnings) or unc_default,
                    confidence_label="unavailable",
                )
            )
            continue

        # Evaluate rule per detected repetition
        for rep in reps:
            f_item = _evaluate_single_rep_rule(
                rule_id=rule_id,
                rule_name=rule_name,
                category=category,
                view_acc=view_acc,
                ref_pages=ref_pages,
                pdf_pages=pdf_pages,
                sections=sections,
                doc_std=doc_std,
                eval_cfg=eval_cfg,
                tol_src=tol_src,
                coaching=coaching,
                unc_default=unc_default,
                rep=rep,
                quality=quality,
            )
            findings.append(f_item)

    return findings


def _evaluate_single_rep_rule(
    *,
    rule_id: str,
    rule_name: str,
    category: str,
    view_acc: str,
    ref_pages: List[int],
    pdf_pages: List[int],
    sections: List[str],
    doc_std: str,
    eval_cfg: Dict[str, Any],
    tol_src: str,
    coaching: Dict[str, Any],
    unc_default: str,
    rep: RepMetrics,
    quality: QualityReport,
) -> Finding:
    eval_type = eval_cfg.get("type")
    result: RuleResult = "cannot_assess"
    val = None
    unit = None
    m_text = "Unavailable"
    explanation = ""
    feedback = coaching.get("cannot_assess", "").strip()
    uncertainty = unc_default
    ts = rep.bottom_time_sec
    fi = rep.bottom_frame
    conf = "unavailable"
    tol_label = tol_src if tol_src in ("prototype_heuristic", "document_explicit") else "not_applicable"

    not_side_warn = not quality.likely_side_view

    if eval_type == "depth_hip_vs_knee":
        min_ratio = float(eval_cfg.get("min_hip_below_knee_ratio", 0.01))
        borderline = float(eval_cfg.get("borderline_margin_ratio", 0.035))
        if not_side_warn:
            explanation = "Camera angle does not appear to be a true side profile; depth relative to parallel is geometrically distorted."
            uncertainty = f"Side-view score is {quality.side_view_score:.0%}. {unc_default}"
        elif rep.depth_hip_below_knee_ratio is None or rep.depth_source == "missing":
            explanation = "Hip or knee landmark was missing/occluded at the bottom position."
        else:
            val = round(rep.depth_femur_angle_deg or 0.0, 1)
            unit = "deg"
            ratio = rep.depth_hip_below_knee_ratio
            rel = "below" if ratio >= 0 else "above"
            m_text = f"Hip {abs(ratio) * 100:.1f}% femur {rel} knee ({val:+.1f}°)"
            is_borderline = abs(ratio - min_ratio) <= borderline
            if ratio >= min_ratio:
                result = "meets_standard"
                explanation = f"At {ts:.2f}s (frame {fi}), the hip center dropped below knee level."
                feedback = coaching.get("meets", "").strip()
            else:
                result = "does_not_meet_standard"
                explanation = f"At {ts:.2f}s (frame {fi}), the hip center stayed above parallel ({m_text})."
                feedback = coaching.get("does_not_meet", "").strip()
            if rep.depth_source == "estimated":
                uncertainty = f"Estimated/interpolated landmark used at bottom. {unc_default}"
            if is_borderline:
                uncertainty = f"Borderline near parallel (within ±{borderline*100:.1f}% femur length heuristic). {uncertainty}"
            conf = _conf_from_source(rep.depth_source, extra_warning=is_borderline)

    elif eval_type == "bar_horizontal_range":
        max_ratio = float(eval_cfg.get("max_drift_to_rom_ratio", 0.14))
        min_cov = float(eval_cfg.get("min_bar_coverage_ratio", 0.55))
        if not quality.camera_stable:
            explanation = "Camera shake/pan detected; apparent horizontal bar travel includes camera movement."
            uncertainty = f"Camera max motion {quality.camera_motion_max:.3f} frame-width/frame. {unc_default}"
        elif not_side_warn:
            explanation = "Camera angle is too oblique to measure horizontal bar drift reliably."
        elif (
            rep.bar_coverage_ratio < min_cov
            or rep.bar_drift_to_rom_ratio is None
            or rep.bar_horizontal_range_px is None
            or rep.bar_vertical_rom_px is None
            or rep.bar_path_source == "missing"
        ):
            explanation = f"Barbell tracking covered only {rep.bar_coverage_ratio:.0%} of this rep (minimum {min_cov:.0%} heuristic required)."
            uncertainty = f"Low coverage or lost track during rep. You can click the bar end in the video to re-seed tracking. {unc_default}"
        else:
            val = round(rep.bar_drift_to_rom_ratio * 100.0, 1)
            unit = "% of ROM"
            m_text = f"{rep.bar_horizontal_range_px:.0f}px drift / {rep.bar_vertical_rom_px:.0f}px ROM ({val:.1f}%)"
            if rep.bar_drift_to_rom_ratio <= max_ratio:
                result = "meets_standard"
                explanation = f"Horizontal bar travel stayed within the {max_ratio*100:.0f}% ROM prototype heuristic."
                feedback = coaching.get("meets", "").strip()
            else:
                result = "does_not_meet_standard"
                explanation = f"Horizontal bar travel ({val:.1f}% of vertical ROM) exceeded the {max_ratio*100:.0f}% prototype heuristic."
                feedback = coaching.get("does_not_meet", "").strip()
            if rep.bar_path_source == "estimated":
                uncertainty = f"Some bar points were interpolated. {unc_default}"
            conf = _conf_from_source(rep.bar_path_source)

    elif eval_type == "bar_midfoot_offset":
        max_fl = float(eval_cfg.get("max_offset_foot_lengths", 0.45))
        min_cov = float(eval_cfg.get("min_bar_coverage_ratio", 0.55))
        if not quality.camera_stable:
            explanation = "Camera movement makes midfoot plumb-line comparison unreliable."
        elif not_side_warn:
            explanation = "Oblique camera angle distorts bar-to-midfoot vertical alignment."
        elif rep.bar_coverage_ratio < min_cov or rep.bar_midfoot_mean_offset_foot_lengths is None or rep.bar_midfoot_source == "missing":
            explanation = "Missing either reliable barbell tracking or visible heel/toe landmarks for midfoot estimation."
        else:
            val = round(rep.bar_midfoot_mean_offset_foot_lengths, 2)
            unit = "foot lengths"
            m_text = f"Mean {val:.2f} foot lengths (max {rep.bar_midfoot_max_offset_foot_lengths:.2f}) from midfoot"
            if val <= max_fl:
                result = "meets_standard"
                explanation = f"Mean bar offset ({val:.2f} foot lengths) stayed within the {max_fl:.2f} heuristic tolerance."
                feedback = coaching.get("meets", "").strip()
            else:
                result = "does_not_meet_standard"
                explanation = f"Mean bar offset ({val:.2f} foot lengths) exceeded the {max_fl:.2f} heuristic tolerance."
                feedback = coaching.get("does_not_meet", "").strip()
            if rep.bar_midfoot_source == "estimated":
                uncertainty = f"Estimated foot or bar points used. {unc_default}"
            conf = _conf_from_source(rep.bar_midfoot_source)

    elif eval_type == "back_angle_at_bottom":
        min_deg = float(eval_cfg.get("min_deg", 30.0))
        max_deg = float(eval_cfg.get("max_deg", 62.0))
        if not_side_warn:
            explanation = "Camera angle does not appear to be a side profile; projected torso angle is distorted."
        elif rep.back_angle_bottom_deg is None or rep.back_angle_source == "missing":
            explanation = "Shoulder or hip landmark was missing/occluded at the bottom position."
        else:
            val = rep.back_angle_bottom_deg
            unit = "deg"
            m_text = f"{val:.1f}° from horizontal"
            if min_deg <= val <= max_deg:
                result = "meets_standard"
                explanation = f"Bottom back angle ({val:.1f}°) sits within the {min_deg:.0f}°–{max_deg:.0f}° prototype range around the document's '~45°' description."
                feedback = coaching.get("meets", "").strip()
            else:
                result = "does_not_meet_standard"
                direction = "more vertical" if val > max_deg else "more horizontal"
                explanation = f"Bottom back angle ({val:.1f}°) is {direction} than the {min_deg:.0f}°–{max_deg:.0f}° prototype range around '~45°'."
                feedback = coaching.get("does_not_meet", "").strip()
            if rep.back_angle_source == "estimated":
                uncertainty = f"Estimated landmark used at bottom. {unc_default}"
            conf = _conf_from_source(rep.back_angle_source)

    elif eval_type == "hip_drive_kinematics":
        max_pause = float(eval_cfg.get("max_bottom_pause_sec", 0.65))
        max_vert = float(eval_cfg.get("max_early_vertical_rise_deg", 12.0))
        max_flop = float(eval_cfg.get("max_early_forward_flop_deg", 10.0))
        if not_side_warn:
            explanation = "Camera angle distorts early-ascent torso angle change."
        elif rep.back_angle_early_ascent_delta_deg is None or rep.hip_drive_source == "missing":
            explanation = "Insufficient landmark stability around the bottom turnaround to measure hip-drive kinematics."
        else:
            delta = rep.back_angle_early_ascent_delta_deg
            pause = rep.bottom_dwell_sec
            val = delta
            unit = "deg change"
            m_text = f"Bottom dwell {pause:.2f}s · early ascent Δ back angle {delta:+.1f}°"
            issues = []
            if pause > max_pause:
                issues.append(f"prolonged bottom dwell ({pause:.2f}s > {max_pause:.2f}s heuristic)")
            if delta > max_vert:
                issues.append(f"torso rose more vertical early ({delta:+.1f}° > +{max_vert:.0f}° heuristic)")
            if delta < -max_flop:
                issues.append(f"torso dropped more horizontal early ({delta:+.1f}° < -{max_flop:.0f}° heuristic)")
            if not issues:
                result = "meets_standard"
                explanation = f"Immediate turnaround ({pause:.2f}s dwell) with steady early-ascent back angle ({delta:+.1f}°)."
                feedback = coaching.get("meets", "").strip()
            else:
                result = "does_not_meet_standard"
                explanation = "Observed " + "; ".join(issues) + "."
                feedback = coaching.get("does_not_meet", "").strip()
            conf = _conf_from_source(rep.hip_drive_source)

    elif eval_type == "knee_vs_toe_sagittal":
        min_off = float(eval_cfg.get("min_offset_foot_lengths", -0.35))
        max_off = float(eval_cfg.get("max_offset_foot_lengths", 0.55))
        if not_side_warn:
            explanation = "Oblique angle distorts knee-to-toe horizontal projection."
        elif rep.knee_forward_foot_lengths is None or rep.knee_vs_toe_source == "missing":
            explanation = "Knee or toe landmark missing/occluded at bottom, or facing direction uncertain."
        else:
            val = rep.knee_forward_foot_lengths
            unit = "foot lengths"
            rel = "in front of toes" if val >= 0 else "behind toes"
            m_text = f"{abs(val):.2f} foot lengths {rel}"
            if min_off <= val <= max_off:
                result = "meets_standard"
                explanation = f"Knee sat {m_text} at the bottom, within the prototype range ({min_off:+.2f} to {max_off:+.2f})."
                feedback = coaching.get("meets", "").strip()
            else:
                result = "does_not_meet_standard"
                explanation = f"Knee sat {m_text} at the bottom, outside the prototype range ({min_off:+.2f} to {max_off:+.2f})."
                feedback = coaching.get("does_not_meet", "").strip()
            conf = _conf_from_source(rep.knee_vs_toe_source)

    elif eval_type == "head_pitch_vs_torso":
        max_up = float(eval_cfg.get("max_upward_pitch_deg", 8.0))
        min_down = float(eval_cfg.get("min_downward_pitch_deg", -65.0))
        if rep.head_pitch_bottom_deg is None or rep.head_pitch_source == "missing":
            explanation = "Ear/nose landmarks were occluded or low confidence at the bottom (common behind plates or rack)."
        else:
            val = rep.head_pitch_bottom_deg
            unit = "deg"
            if val < -2.0:
                direction = "downward head tilt"
            elif val > 2.0:
                direction = "slight upward tilt" if val <= max_up else "upward head tilt"
            else:
                direction = "near-level head tilt"
            m_text = f"{val:+.1f}° ({direction})"
            if min_down <= val <= max_up:
                result = "meets_standard"
                explanation = (
                    f"Head tilt proxy ({val:+.1f}°) stayed within the neutral/downward heuristic band "
                    f"({min_down:.0f}° to {max_up:+.0f}°)."
                )
                feedback = coaching.get("meets", "").strip()
            else:
                result = "does_not_meet_standard"
                explanation = f"Head tilt proxy ({val:+.1f}°) fell outside the neutral-to-downward heuristic band ({min_down:.0f}° to {max_up:+.0f}°)."
                feedback = coaching.get("does_not_meet", "").strip()
            # Head pitch is only ever a proxy for eye gaze
            conf = "low" if rep.head_pitch_source == "estimated" else "medium"
    else:
        explanation = f"Unknown evaluation type '{eval_type}' in skill file."

    return Finding(
        id=f"rep{rep.rep_index}_{rule_id}",
        scope="rep",
        rep_index=rep.rep_index,
        rule_id=rule_id,
        rule_name=rule_name,
        category=category,
        view_assessability=view_acc,  # type: ignore[arg-type]
        result=result,
        source_reference_pages=ref_pages,
        source_pdf_pages=pdf_pages,
        source_sections=sections,
        document_standard=doc_std,
        tolerance_source=tol_label,  # type: ignore[arg-type]
        timestamp_sec=ts,
        frame_index=fi,
        measurement_value=val,
        measurement_unit=unit,
        measurement_text=m_text,
        explanation=explanation,
        actionable_feedback=feedback,
        uncertainty_note=uncertainty,
        confidence_label=conf,  # type: ignore[arg-type]
    )
