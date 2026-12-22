# Verification Evidence

## 1. Common Sample Video (`https://youtube.com/shorts/TRvg083BrXY`)
- **Video properties:** `1080×1920` (9:16 portrait), `30 fps`, `7.87s`, `236 frames`, side profile (`left` facing, `side_view_score: 0.971`).
- **Artifacts in this folder:**
  - `sample_common_rep1_bottom.jpg` — Frame `f62` (`2.07s`, Rep 1 bottom) with landmarks, outer bumper-plate ring, barbell center, knee-level depth line, and trail.
  - `sample_common_mid_ascent.jpg` — Frame `f144` (mid-rep) showing exact bumper-plate circle lock.
  - `sample_common_rep2_bottom.jpg` — Frame `f178` (`5.93s`, Rep 2 bottom).
  - `ui_common_sample_summary.jpg` — App summary screen (`2 reps · 7 met · 5 need attention · 2 side-view cannot assess · 9 total cannot assess`).
  - `ui_common_sample_rep2_findings.jpg` — Synchronized player + Rep 2 findings showing `ref p. X` citations, `Heuristic tol.` tags, click-to-jump timestamps, and uncertainty notes.

### What Was Checked
| Area | Result |
|---|---|
| **Landmark placement** | Lower-body points (`hip`, `knee`, `ankle`, `heel`, `toe`) lock accurately onto joints and shoe edges. Face landmarks (`nose`, `ear`) hidden behind the black 45 lb bumper plate are masked as `missing` (preventing MediaPipe's fake `96%–97%` visibility hallucination). `shoulder`/`elbow` inside the plate circle are downgraded to hollow yellow `estimated` markers. |
| **Bar path** | Two-stage outer plate detection (`plate_radius_norm = 0.1537`) + per-frame anchored circle locking (`r ± 14%`) achieved `100%` coverage/measured across all 236 frames. Rep 1: `86px drift / 536px ROM (16.1%)`; Rep 2: `85px drift / 536px ROM (15.8%)`. |
| **Source citations** | Every finding cites its exact `ref p. X` (combined PDF page shown in hover tooltip) and separates qualitative document standards from `prototype_heuristic` tolerances. |
| **Final feedback** | Rep 1 depth (`-0.6°`, borderline) flagged `LOW CONF.`; Rep 2 depth (`-2.8°`, higher) flagged `HIGH CONF.`. `eye_gaze_neck` returned `Cannot assess` on both reps due to plate occlusion. All 7 non-side-view/partial rules returned `Cannot assess`. |

---

## 2. Unsuitable / Negative-Case Video (Non-Squat Railway Clip + Invalid File)
- **Artifacts in this folder:**
  - `ui_unsuitable_clip_summary.png` — `Video Quality: Poor`, `0 Reps · 0 Meets · 0 Needs work · 14 Cannot assess`, explicit warnings (`19%` landmark visibility, missing heel/toe, `low confidence (36%)` bar tracking, no rep detected).
  - `ui_unsuitable_clip_findings.jpg` — Refuses to invent form verdicts; all rules cleanly return `Cannot assess` with clear next steps.
- **Invalid format test:** Dragging a `.jpg` file returned a clear red banner: `Unsupported file format '.jpg'. Supported: .avi, .m4v, .mov, .mp4, .webm`.
- **Short clip test:** `<1s` clip cleanly failed validation with a duration error message.
- **Synthetic shaky camera test:** Full-frame affine shake (`22px` x / `12px` y on `540px` width) flagged `camera_stable = False` (`avg=0.0124, max=0.0194`).

---

## 3. Additional Recommended Check (Manual)
Record a second *real* difficult gym squat video (e.g., front-facing 45° angle, cropped feet, or handheld shake) if you'd like to supplement the non-squat railway clip and synthetic shake test during the live walkthrough.
