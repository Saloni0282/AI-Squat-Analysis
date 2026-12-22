# 15-Minute Live Interview Walkthrough Guide

## Part 1 — Product & Customer Pitch (~5 minutes)
**Target Customer:** Online strength coaches (who review 50–200 form-check videos/week in WhatsApp/Google Drive) and solo barbell lifters without an in-person coach.

**Pain Point:** Scrubbing videos manually is slow, generic AI fitness apps hallucinate confident advice on bad angles, and coaches don't trust black-box scores that disagree with their coaching methodology.

**Solution (`SquatCheck`):** Upload a side-view squat clip → get synchronized overlays (landmarks + bar path + midfoot line) and rep-by-rep feedback **grounded strictly in your own coaching document** (`ref pp. 1–35`), with click-to-jump evidence frames and honest **`cannot assess`** verdicts when video quality isn't good enough.

**Why it wins commercially:**
- **Trust over hype:** Coaches trust tools that admit when plates block the hip or the angle is wrong.
- **Custom methodology as a skill:** Any gym or federation can swap `squat_rules.yaml` for their own standard (e.g., high-bar weightlifting vs. IPF powerlifting depth) with zero engineering rewrite.
- **Near-zero unit economics:** Local/edge computer vision keeps inference pennies-per-video (~\$0 in deterministic mode).

**Key objection to handle smoothly:**
- *"What if the auto bar tracker misses a black bumper plate?"* → We show `low_confidence` honestly instead of faking a line from the shoulder, AND offer a 1-click plate re-seed directly on the video.

---

## Part 2 — Live Demo & Technical Deep Dive (~10 minutes)
1. **Fresh upload** on the common sample video (`TRvg083BrXY`) or the interviewer's video.
2. **Walk through the overlays:**
   - Solid filled dot = **measured** high-visibility detection
   - Hollow dashed amber dot = **estimated** (low confidence or ≤6-frame linear interpolation)
   - Blue trail = descent · Orange trail = ascent · Green dashed = midfoot plumb line
   - Point out exact pixel-space `object-contain` mapping (works on portrait 9:16 AND landscape 16:9).
3. **Click a finding card → jump right to the exact frame/timestamp.** Highlight:
   - Result badge (`Meets` / `Does not meet` / `Cannot assess`)
   - Citation pill (`ref p. 2, 15, 17` + combined PDF page tooltip)
   - **`Heuristic tol.`** pill separating PDF qualitative rules from prototype tolerances
   - Uncertainty disclosure (e.g., joint center vs. shorts-crease/patella surface offset).
4. **Live skill change demo (huge wow moment!):**
   - Click **Skill Rules → Edit YAML live**
   - Change e.g. `back_angle` bounds or `depth` `min_hip_below_knee_ratio` or set `eye_gaze_neck.enabled: false`
   - Click **Save & Re-assess Video** → watch verdicts update in < 1 second without re-processing the video!
5. **Trace the critical path when asked:**
   - `frontend/src/api.js` → `backend/app/main.py` (`/api/analyze` background thread)
   - `video_validation.py` → `pose_tracker.py` → `barbell_tracker.py` → `biomechanics.py` → `skill_evaluator.py` → `coaching_agent.py`
   - `frontend/src/components/VideoOverlayPlayer.jsx` (`computeContainRect`, `findNearestFrame`, canvas draw loop).
6. **Show an unsuitable video** (front view / shaky / clipped feet) → prove quality gate triggers warnings & `cannot_assess`.

## Likely Questions & Crisp Answers
- *"Why didn't you burn annotations into an MP4?"* → Canvas overlay gives instant seek, layer toggles, click-to-seed, crisp HiDPI text, and zero `ffmpeg` delay. Burned-in export is a straightforward next step.
- *"Did you invent thresholds?"* → No. Every numeric cutoff (`max_drift_to_rom_ratio: 0.14`, `back_angle: 30°–62°`, etc.) is explicitly tagged `tolerance_source: prototype_heuristic` in YAML and the UI, separate from the document's qualitative standard.
- *"How do you know you didn't fool yourself with AI-generated code?"* → Share your portrait aspect-ratio math check, your wall-plate vs. moving-bar clustering check, and your real video verification notes in `AI_USAGE.md`.
