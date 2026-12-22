# SquatCheck — Document-Grounded AI Squat Analysis

A working consumer web prototype that accepts a side-view barbell squat video, tracks visible body landmarks and barbell path, segments repetitions, and evaluates each rep against a **separate, live-editable agent skill** derived from the supplied reference PDF (**reference pages 1–35** / combined PDF pages 4–38).

## Key Features
- **Live end-to-end flow:** Upload → Validation → MediaPipe Pose → OpenCV Barbell Tracker → Rep Segmentation → Skill Assessment → Synchronized Overlay & Findings. No pre-made results.
- **Separate editable skill:** [`skills/squat_rules.yaml`](./skills/squat_rules.yaml) and [`skills/squat_analysis_skill.md`](./skills/squat_analysis_skill.md). Edit any rule in VS Code or inside the in-app **Skill Rules** drawer and click **Save & Re-assess Video** without rewriting code or re-running pose tracking.
- **Document-grounded citations:** Every finding cites its exact `ref p. X` (and combined PDF page tooltip), separates *document standards* from clearly tagged *prototype heuristic tolerances*, and lists which criteria **cannot** be assessed from a side-view video.
- **Measured vs. Estimated transparency:** Solid markers/lines = direct high-confidence detections; hollow dashed amber markers = estimated/interpolated points (≤ 6 frames); missing/occluded gaps are never hallucinated.
- **Honest barbell tracking:** Uses OpenCV `HoughCircles` auto-detection (favoring circles moving with the lifter rather than static wall plates) + Lucas-Kanade optical flow with forward-backward check & template correlation. Never silently substitutes shoulder coordinates. Includes **Click Bar End to Re-seed** if auto-detection misses.
- **Quality gate:** Detects oblique/non-side camera angles, handheld shake/pan, clipped limbs, and missing feet/barbell — returning **`cannot assess`** instead of inventing precision.

## Architecture
- **Frontend:** React 18 + Vite (`frontend/`) with synchronized HTML5 `<video>` + HiDPI `<canvas>` overlay (`object-contain` math ensures portrait 9:16 videos like YouTube Shorts align accurately).
- **Backend:** Python 3.11 + FastAPI (`backend/`), MediaPipe BlazePose (`mp.solutions.pose`), OpenCV headless, PyYAML, optional Gemini phrasing layer (`coaching_agent.py`).
- **Skill:** `skills/squat_rules.yaml` + `skills/squat_analysis_skill.md` (loaded live from disk on every run and `/api/reassess`).

## Setup (Local)

### Prerequisites
- Python **3.11**
- Node.js **18+** and npm

### 1. Backend
```powershell
cd "c:\Users\Saloni\Downloads\Scout Project"
py -3.11 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --port 8000
```

### 2. Frontend (separate terminal)
```powershell
cd "c:\Users\Saloni\Downloads\Scout Project\frontend"
npm install
npm run dev
```
Open `http://localhost:5173`.

### Environment Variables (optional)
Copy `.env.example` to `.env` if you want to customize limits or enable optional LLM phrasing:
- `GEMINI_API_KEY` — *optional*. Leave empty to run 100% locally using deterministic rule-grounded prose. When set, Gemini only rephrases the executive summary/actions without changing deterministic verdicts.
- `GEMINI_MODEL` — defaults to `gemini-2.0-flash`.
- `MAX_UPLOAD_MB` — defaults to `100`.
- `MAX_VIDEO_SECONDS` — defaults to `90`.
- `MAX_ANALYSIS_FPS` — defaults to `30`.
- `MAX_FRAME_WIDTH` — defaults to `960`.
- `VITE_API_BASE_URL` — optional frontend API override (dev proxy forwards `/api` → `http://localhost:8000`).

> Never commit `.env` or secret API key values.

## Testing & Verification Checklist
1. Download the common sample video (`https://youtube.com/shorts/TRvg083BrXY`) as `.mp4` and upload via the UI.
2. Verify landmarks align with hip/knee/ankle/shoulder on frame-by-frame playback (check **portrait 9:16 alignment**).
3. Verify barbell path follows the plate/sleeve center (use **Click bar end to re-seed** if auto-detect drifts and compare before/after).
4. Upload at least one **difficult/unsuitable video** (e.g., front-facing angle, heavy occlusion, feet cut off, or handheld shaky clip) and confirm the app surfaces warnings and **`cannot assess`** findings honestly.
5. Open **Skill Rules → Edit YAML live**, change a rule (e.g., toggle `enabled: false` or modify `back_angle` bounds), click **Save & Re-assess Video**, and confirm verdicts update immediately.

## Disclosure of Mocked / Manual Parts
- **Zero mocked results:** Every video upload runs live through OpenCV, MediaPipe, and the rule engine.
- **Optional manual step:** If automatic circular-plate detection loses confidence on a cluttered rack or dark bumper plate, the user can manually click the barbell end on one frame to re-seed tracking (`user_seeded` status is explicitly disclosed).
- **Out of scope / manual review:** `bar_placement` (below spine of scapula), `wrist_elbow_alignment`, and `rack_and_unrack_safety` return `cannot_assess` automatically with manual inspection guidance, while front/rear-view rules (`knees_out_tracking`, `stance_width_toe_angle`, `grip_width_symmetry`) and non-visual rules (`breathing_chalk_progression`) return `cannot_assess` by camera geometry.
