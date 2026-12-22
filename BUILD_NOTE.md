# Build Note — SquatCheck

## 1. Architecture & Critical Path
```text
Browser Upload (React + Vite)
  → POST /api/analyze (FastAPI saves file & spawns background worker thread)
  → video_validation.py (format, size, readability, duration, fps)
  → pose_tracker.py (MediaPipe Pose near-side selection + background camera motion)
  → barbell_tracker.py (HoughCircles auto-seed + LK optical flow FB-check + NCC template)
  → biomechanics.py (pixel-space angles, hip_y rep segmentation, quality gate)
  → skill_evaluator.py (reads skills/squat_rules.yaml live → rep & set Findings)
  → coaching_agent.py (deterministic prose OR optional grounded Gemini summary)
  → Synchronized <video> + HiDPI <canvas> overlay + clickable timestamp findings
```

## 2. Model & Tool Choices (and Why)
| Component | Choice | Reason |
|---|---|---|
| Pose tracking | **MediaPipe BlazePose** (`mp.solutions.pose`, complexity 1) | Free, fast locally on CPU (~0 cost/video), outputs per-landmark `visibility` confidence needed for honest measured vs. estimated tagging. |
| Barbell tracking | **OpenCV `HoughCircles` + PyrLK optical flow (forward-backward check) + `matchTemplate` NCC** | Standard pose models do *not* track barbells. Combining circle detection relative to shoulder motion + optical flow + manual click-to-seed fallback avoids faking bar path from shoulders. |
| Video overlays | **Synchronized HTML5 `<video>` + `<canvas>`** | Zero server-side `ffmpeg` re-encoding latency, crisp vector lines at any resolution, allows live layer toggles & click-to-seek. Explicitly accepted by assignment brief. |
| Rule engine | **Standalone YAML (`skills/squat_rules.yaml`) + deterministic Python evaluator** | Keeps rules readable, auditable, and hot-reloadable without code changes; prevents hallucinated verdicts or invented PDF cutoffs. |
| Phrasing layer | **Deterministic default + optional Gemini (`gemini-2.0-flash`)** | Runs out of the box with zero API keys/cost; when enabled, Gemini only rephrases grounded JSON evidence and cannot alter verdicts. |
| Job execution | **FastAPI + background `threading.Thread` + JSON persistence** | Right-sized for a 4–6h prototype — no Redis/Celery/Postgres overhead, survives reload via `backend/data/jobs/*.json`. |

## 3. Time Spent & Cost Estimate
- **Actual time spent:** ~2 hours (PDF analysis, standalone skill design, full-stack build, live HTTP/vision verification, and real-video debugging on `TRvg083BrXY` + an unsuitable clip).
- **Build cost:** ~\$0 (local Python/Node + free MediaPipe/OpenCV; AI coding assistant subscription only if applicable).
- **Per-video runtime cost:**
  - Default deterministic mode: **~\$0.00 / video** (CPU-only local compute).
  - With optional `GEMINI_API_KEY` (`gemini-2.0-flash`): **< \$0.001 / video** (~1.5k input tokens + ~300 output tokens for summary phrasing).
- **Why local hosting:** Fast, zero cloud billing surprises, avoids uploading personal gym videos to third-party storage during a hiring prototype. Docker/Cloud Run or Railway + Vercel is straightforward for production deployment.

## 4. Key Trade-offs
1. **Canvas overlay vs. burned-in MP4:** Better UX, instant seeking, layer toggles, and no `ffmpeg` dependency; trade-off is you cannot directly download a single annotated `.mp4` yet.
2. **Deterministic evaluator vs. pure LLM agent:** Eliminates hallucinated pass/fail scores and keeps per-video cost near zero; trade-off is less nuanced free-form coaching unless `GEMINI_API_KEY` is enabled.
3. **Python 3.11 pinned dependencies:** Chosen for reliable prebuilt `mediapipe` and `opencv-python-headless` wheels on Windows (avoiding Python 3.14 wheel gaps).
4. **Heuristic tolerances separated from document standards:** The PDF is mostly qualitative (*"below parallel"*, *"about 45°"*). Rather than claiming invented numeric cutoffs belong to the PDF, every numeric tolerance is labeled `tolerance_source: prototype_heuristic`.

## 5. Known Limitations & What's Unfinished
- **Surface landmark offset:** Pose detectors estimate anatomical hip/knee *joint centers*, not the exact shorts-crease apex (**B**) and top of patella (**A**) shown in Figure 2-1 (ref p. 2). Borderline squats near parallel are flagged with extra uncertainty.
- **No physical scale calibration:** Bar drift is reported in pixels and `% of vertical ROM` (not cm/inches) because plate diameter/camera distance aren't calibrated.
- **Bar occlusion behind racks/arms:** Dark bumper plates in dim gyms or behind upright posts can break optical flow; the user can click-to-seed the plate center to recover.
- **Light vs. heavy load unknown:** Ref p. 8 notes bar may sit slightly forward of midfoot at very light loads; video alone cannot reliably tell bar weight.
- **Single-angle limits:** Knees-out tracking, stance width, toe angle, and grip symmetry require front/rear/45° views and always return `cannot_assess`.
- **Unfinished / next steps:** Annotated MP4 export, automatic camera perspective calibration using known 45 lb / 20 kg plate diameter (450 mm) for real-cm bar drift, multi-angle sync (side + front), and rack-upright detection.
