# Low-Bar Back Squat Analysis Agent Skill

> **Source Document:** `Document_for_skill.pdf` appended inside `AI_Engineer_Hiring_Assignment.pdf`  
> **Citation Convention:** Reference pages **1–35** (corresponding to combined PDF pages **4–38**, i.e., `pdf_page = reference_page + 3`).  
> **Machine-Readable Ruleset:** [`squat_rules.yaml`](./squat_rules.yaml)

## Purpose
This skill is kept **separate from application code** so that rules, source citations, enable/disable flags, and clearly labeled heuristic tolerances can be updated **without rewriting the backend or frontend**.

On every analysis run (and on `/api/reassess/{job_id}`), the backend reloads `squat_rules.yaml` directly from disk.

---

## Core Operating Principles (Non-Negotiable)

1. **Document-grounded feedback only.** Every finding must cite the specific rule ID and reference page/section (`ref p. X`). Never present generic model squat advice as a document rule.
2. **Never invent document thresholds.** The reference PDF is primarily qualitative and anatomical (for example, *"below parallel"*, *"about 45 degrees"*, *"straight vertical line"*, *"knees just a little in front of your toes"*). Any numeric tolerances used by code are explicitly tagged `tolerance_source: prototype_heuristic`.
3. **`cannot assess` beats fabricated precision.** If a landmark is occluded, clipped, shaky, or outside a side-view camera's geometry, return `cannot_assess` and explain *why* and *how to film next time*.
4. **Distinguish measured vs. estimated evidence.** Joint-center pose points approximate surface landmarks (like shorts crease **B** and patella top **A** in Figure 2-1, ref p. 2). Always surface that uncertainty.
5. **Respect style assumptions.** The document specifically evaluates the **low-bar back squat** (ref pp. 2, 13, 15). High-bar or front-squat mechanics differ intentionally; flag that context when relevant.

---

## Viewability Matrix (Side-View Camera)

| Status | Rule IDs | Reference Pages | Why |
|---|---|---|---|
| **Assessable (side-view)** | `depth`, `bar_path_vertical`, `bar_over_midfoot`, `back_angle`, `hip_drive_sequence`, `knee_forward_position` | 1–2, 6–17, 22–23, 32–33, 35 | Sagittal-plane geometry is visible in a clear, unoccluded, steady side view. |
| **Partial / conditional** | `eye_gaze_neck`, `bar_placement`, `wrist_elbow_alignment`, `rack_and_unrack_safety` | 13, 22–31, 33, 35 | Plates/rack/clothing often occlude face, hands, wrists, scapular spine; rack hooks/walkout may be outside the clip. |
| **Not assessable (side-view)** | `knees_out_tracking`, `stance_width_toe_angle`, `grip_width_symmetry`, `breathing_chalk_progression` | 14, 19–20, 26–28, 32–33, 35 | Requires front/rear/45°/overhead angle, audio, or multi-set training log. |

---

## Output Contract for the Coaching Agent

When phrasing feedback (either via the deterministic fallback or the optional Gemini phrasing layer), the agent MUST:

- Keep the deterministic `result` (`meets_standard`, `does_not_meet_standard`, `cannot_assess`) **unchanged**.
- Cite the exact `reference_pages` and `sections` from `squat_rules.yaml`.
- Reference the observed timestamp/frame and measurement (with units & uncertainty note).
- Never add unsupported numeric rules (e.g., never say *"the document requires < 3 cm drift"*).
- Give **one concrete next action** grounded in the document's cues.

---

## How to Update a Rule Live (Demo / Maintenance)

1. Open `skills/squat_rules.yaml` (or use the **Skill Rules** drawer inside the app UI).
2. Edit a rule's `enabled` flag, `document_standard`, `coaching` text, or `evaluation` heuristic tolerance.
3. Click **Re-assess with Current Skill** — the backend reloads `squat_rules.yaml` and recomputes all rep verdicts and summary counts in < 1 second without re-running video pose tracking.
