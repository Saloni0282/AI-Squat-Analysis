from __future__ import annotations
from pathlib import Path
from typing import Dict, List, Literal, Optional, Tuple
import cv2
import numpy as np

from .config import MAX_FRAME_WIDTH
from .models import FrameData, Point2D


def _load_sampled_gray_frames(
    video_path: Path, target_frame_indices: List[int]
) -> Tuple[List[np.ndarray], int, int]:
    """Load exact frame indices used by pose tracker as resized grayscale arrays."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError("Could not open video for barbell tracking.")
    wanted = set(target_frame_indices)
    max_needed = max(wanted) if wanted else 0
    out: Dict[int, np.ndarray] = {}
    w_out, h_out = 0, 0
    try:
        idx = 0
        while idx <= max_needed:
            ok, bgr = cap.read()
            if not ok:
                break
            if idx in wanted:
                h, w = bgr.shape[:2]
                if w > MAX_FRAME_WIDTH:
                    scale = MAX_FRAME_WIDTH / float(w)
                    bgr = cv2.resize(bgr, (MAX_FRAME_WIDTH, int(h * scale)), interpolation=cv2.INTER_AREA)
                h_out, w_out = bgr.shape[:2]
                out[idx] = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            idx += 1
    finally:
        cap.release()

    gray_list = [out.get(fi) for fi in target_frame_indices]
    # Replace rare missing read with neighbor
    last_good = next((g for g in gray_list if g is not None), None)
    if last_good is None:
        raise RuntimeError("No frames loaded for barbell tracking.")
    filled: List[np.ndarray] = []
    for g in gray_list:
        if g is not None:
            last_good = g
        filled.append(last_good)
    return filled, w_out, h_out


def _extract_patch(gray: np.ndarray, cx: float, cy: float, half: int) -> Optional[np.ndarray]:
    h, w = gray.shape[:2]
    x0, y0 = int(round(cx - half)), int(round(cy - half))
    x1, y1 = x0 + 2 * half, y0 + 2 * half
    if x0 < 0 or y0 < 0 or x1 > w or y1 > h:
        return None
    return gray[y0:y1, x0:x1].copy()


def _track_direction(
    grays: List[np.ndarray],
    start_pos: int,
    seed_xy: Tuple[float, float],
    step: int,
    template_half: int = 22,
    shoulder_xy_list: Optional[List[Optional[Tuple[float, float]]]] = None,
    plate_r_px: Optional[float] = None,
) -> Dict[int, Point2D]:
    """
    Track a user-seeded or auto-detected barbell end/plate center using
    anchored outer-plate HoughCircle locking (when plate_r_px is known) fused with
    Lucas-Kanade optical flow (forward-backward consistency) + template correlation.
    """
    n = len(grays)
    h, w = grays[0].shape[:2]
    results: Dict[int, Point2D] = {}

    sx, sy = seed_xy
    template = _extract_patch(grays[start_pos], sx, sy, template_half)
    if template is None:
        template_half = max(10, min(int(sx), int(sy), w - int(sx) - 1, h - int(sy) - 1))
        template = _extract_patch(grays[start_pos], sx, sy, template_half)

    results[start_pos] = Point2D(
        x=round(sx / float(w), 5),
        y=round(sy / float(h), 5),
        confidence=0.92,
        source="measured",
    )

    prev_gray = grays[start_pos]
    prev_xy = np.array([sx, sy], dtype=np.float32)
    lost_streak = 0
    max_search_r = int(max(36, w * 0.08))

    lk_params = dict(
        winSize=(25, 25),
        maxLevel=3,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.03),
    )

    i = start_pos + step
    while 0 <= i < n:
        curr_gray = grays[i]
        p0 = prev_xy.reshape(1, 1, 2)
        p1, st1, _ = cv2.calcOpticalFlowPyrLK(prev_gray, curr_gray, p0, None, **lk_params)
        fb_ok = False
        lk_conf = 0.0
        cand_xy: Optional[np.ndarray] = None

        if p1 is not None and st1 is not None and st1[0, 0] == 1:
            p0r, st2, _ = cv2.calcOpticalFlowPyrLK(curr_gray, prev_gray, p1, None, **lk_params)
            if p0r is not None and st2 is not None and st2[0, 0] == 1:
                fb_err = float(np.linalg.norm(p0r[0, 0] - prev_xy))
                if fb_err < 3.5:
                    fb_ok = True
                    cand_xy = p1[0, 0]
                    lk_conf = float(np.clip(1.0 - fb_err / 5.0, 0.35, 0.96))

        # Validate/re-acquire via normalized cross-correlation against initial template
        ncc_score = 0.0
        ncc_xy: Optional[np.ndarray] = None
        if template is not None:
            ref_xy = cand_xy if cand_xy is not None else prev_xy
            rx0 = max(0, int(ref_xy[0] - max_search_r))
            ry0 = max(0, int(ref_xy[1] - max_search_r))
            rx1 = min(w, int(ref_xy[0] + max_search_r))
            ry1 = min(h, int(ref_xy[1] + max_search_r))
            roi = curr_gray[ry0:ry1, rx0:rx1]
            if roi.shape[0] > template.shape[0] and roi.shape[1] > template.shape[1]:
                resp = cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED)
                _, max_val, _, max_loc = cv2.minMaxLoc(resp)
                ncc_score = float(max_val)
                ncc_xy = np.array(
                    [rx0 + max_loc[0] + template_half, ry0 + max_loc[1] + template_half],
                    dtype=np.float32,
                )

        chosen_xy: Optional[np.ndarray] = None
        conf = 0.0
        if fb_ok and cand_xy is not None and ncc_score >= 0.45 and ncc_xy is not None:
            dist = float(np.linalg.norm(cand_xy - ncc_xy))
            if dist < template_half * 0.9:
                chosen_xy = 0.65 * cand_xy + 0.35 * ncc_xy
                conf = min(0.97, 0.5 * lk_conf + 0.5 * ncc_score)
            else:
                chosen_xy = ncc_xy if ncc_score > 0.65 else cand_xy
                conf = max(0.45, 0.7 * max(lk_conf, ncc_score))
        elif fb_ok and cand_xy is not None:
            chosen_xy = cand_xy
            conf = lk_conf * 0.85
        elif ncc_score >= 0.58 and ncc_xy is not None:
            chosen_xy = ncc_xy
            conf = ncc_score * 0.85

        # Sanity check: reject huge single-frame jump or leaving image bounds
        if chosen_xy is not None:
            cx, cy = float(chosen_xy[0]), float(chosen_xy[1])
            jump = float(np.linalg.norm(chosen_xy - prev_xy))
            if not (2 <= cx <= w - 3 and 2 <= cy <= h - 3) or jump > w * 0.14:
                chosen_xy = None

        # High-precision outer bumper-plate circle lock (prevents drift on flat black rubber!)
        if plate_r_px is not None and plate_r_px >= 40:
            anchor = chosen_xy if chosen_xy is not None else prev_xy
            pad = int(plate_r_px * 1.38)
            cx0 = max(0, int(anchor[0] - pad))
            cy0 = max(0, int(anchor[1] - pad))
            cx1 = min(w, int(anchor[0] + pad))
            cy1 = min(h, int(anchor[1] + pad))
            crop = curr_gray[cy0:cy1, cx0:cx1]
            if crop.shape[0] > plate_r_px * 1.8 and crop.shape[1] > plate_r_px * 1.8:
                c_res = cv2.HoughCircles(
                    cv2.GaussianBlur(crop, (5, 5), 1.2),
                    cv2.HOUGH_GRADIENT,
                    dp=1.2,
                    minDist=int(plate_r_px * 0.8),
                    param1=95,
                    param2=28,
                    minRadius=max(30, int(plate_r_px * 0.86)),
                    maxRadius=int(plate_r_px * 1.14),
                )
                if c_res is not None:
                    best_c = min(
                        c_res[0],
                        key=lambda c: np.hypot((cx0 + float(c[0])) - float(anchor[0]), (cy0 + float(c[1])) - float(anchor[1])),
                    )
                    cc_xy = np.array([cx0 + float(best_c[0]), cy0 + float(best_c[1])], dtype=np.float32)
                    if float(np.linalg.norm(cc_xy - prev_xy)) <= max(38.0, w * 0.08):
                        chosen_xy = cc_xy
                        conf = max(conf, 0.90)

        # Reject drifting too far from shoulder horizontally (prevents locking onto rack/wall)
        if chosen_xy is not None and shoulder_xy_list and shoulder_xy_list[i] is not None:
            shx, shy = shoulder_xy_list[i]
            if abs(float(chosen_xy[0]) - shx) > w * 0.28 or abs(float(chosen_xy[1]) - shy) > h * 0.28:
                chosen_xy = None

        if chosen_xy is not None and conf >= 0.45:
            results[i] = Point2D(
                x=round(float(chosen_xy[0]) / float(w), 5),
                y=round(float(chosen_xy[1]) / float(h), 5),
                confidence=round(float(conf), 3),
                source="measured",
            )
            prev_xy = chosen_xy
            lost_streak = 0
        else:
            results[i] = Point2D(source="missing", confidence=round(float(conf), 3))
            lost_streak += 1
            if lost_streak > 15:
                # Stop tracking after prolonged loss rather than locking onto noise
                for j in range(i + step, n if step > 0 else -1, step):
                    results[j] = Point2D(source="missing", confidence=0.0)
                break

        prev_gray = curr_gray
        i += step

    return results


def _auto_detect_bar_seed(
    grays: List[np.ndarray],
    frames: List[FrameData],
    w: int,
    h: int,
) -> Optional[Tuple[int, Tuple[float, float], float, float]]:
    """
    Search for the circular barbell bumper plate near the shoulder across sampled
    frames using HoughCircles (two-stage: find outer plate circle, then snap to
    concentric inner sleeve/cap if present).
    Prefer candidates that:
      1. Sit near the lifter's shoulder/upper-back height.
      2. Move smoothly WITH the lifter's vertical squat motion (rejects static wall plates!).
    Returns (start_pos, (cx_px, cy_px), plate_radius_px, score) or None.
    """
    sh_ys = [
        f.landmarks["shoulder"].y * h
        for f in frames
        if f.landmarks.get("shoulder") and f.landmarks["shoulder"].y is not None
    ]
    if not sh_ys:
        return None
    y_motion_range = max(sh_ys) - min(sh_ys)

    probe_positions = np.linspace(0, max(0, len(frames) - 1), num=min(14, len(frames)), dtype=int).tolist()
    candidates: List[Dict] = []

    min_dim = min(w, h)
    # Typical bumper plate radius in a side-view squat frame is ~8%-20% of min dimension
    min_plate_r = max(48, int(min_dim * 0.08))
    max_plate_r = max(100, int(min_dim * 0.21))

    for pos in probe_positions:
        sh = frames[pos].landmarks.get("shoulder")
        if sh is None or sh.x is None or sh.y is None:
            continue
        sh_x, sh_y = sh.x * w, sh.y * h
        roi_half_x = int(w * 0.28)
        roi_half_y = int(h * 0.18)
        x0 = max(0, int(sh_x - roi_half_x))
        y0 = max(0, int(sh_y - roi_half_y))
        x1 = min(w, int(sh_x + roi_half_x))
        y1 = min(h, int(sh_y + roi_half_y))
        roi = grays[pos][y0:y1, x0:x1]
        if roi.shape[0] < 80 or roi.shape[1] < 80:
            continue

        blur = cv2.GaussianBlur(roi, (7, 7), 1.5)
        circles = cv2.HoughCircles(
            blur,
            cv2.HOUGH_GRADIENT,
            dp=1.2,
            minDist=max(45, int(min_plate_r * 0.9)),
            param1=100,
            param2=36,
            minRadius=min_plate_r,
            maxRadius=max_plate_r,
        )
        if circles is None:
            continue
        for c in circles[0][:5]:
            cx = x0 + float(c[0])
            cy = y0 + float(c[1])
            r = float(c[2])
            dist_sh = float(np.hypot(cx - sh_x, cy - sh_y))
            prox_score = float(np.clip(1.0 - dist_sh / max(w * 0.26, 1.0), 0.0, 1.0))

            # Verify interior looks like a solid plate (uniform-ish darker interior vs noisy gym rack)
            yy, xx = np.ogrid[: grays[pos].shape[0], : grays[pos].shape[1]]
            ring_mask = ((xx - cx) ** 2 + (yy - cy) ** 2 <= (r * 0.85) ** 2) & (
                (xx - cx) ** 2 + (yy - cy) ** 2 >= (r * 0.30) ** 2
            )
            ring_vals = grays[pos][ring_mask]
            if ring_vals.size < 50:
                continue
            ring_std = float(np.std(ring_vals))
            ring_mean = float(np.mean(ring_vals))
            # Solid matte bumper plates usually have low-to-moderate internal intensity variance
            solid_bonus = 0.45 if ring_std < 48.0 else 0.0
            dark_bonus = 0.25 if ring_mean < 110.0 else 0.0

            candidates.append(
                {
                    "pos": pos,
                    "cx": cx,
                    "cy": cy,
                    "r": r,
                    "sh_dx": cx - sh_x,
                    "sh_dy": cy - sh_y,
                    "score": prox_score + solid_bonus + dark_bonus,
                }
            )

    if not candidates:
        return None

    best_group_score = -1.0
    best_seed: Optional[Dict] = None
    best_r: float = float(min_plate_r)
    cluster_tol = max(24.0, w * 0.055)

    for cand in candidates:
        matches = [
            o
            for o in candidates
            if abs(o["sh_dx"] - cand["sh_dx"]) < cluster_tol and abs(o["sh_dy"] - cand["sh_dy"]) < cluster_tol
        ]
        unique_frames = len({m["pos"] for m in matches})
        avg_score = float(np.mean([m["score"] for m in matches]))
        cy_vals = [m["cy"] for m in matches]
        vert_move = max(cy_vals) - min(cy_vals) if len(cy_vals) > 1 else 0.0
        move_bonus = 0.0
        if y_motion_range > 20 and unique_frames >= 2:
            move_bonus = 0.50 if vert_move > y_motion_range * 0.25 else -0.50

        total = unique_frames * 0.45 + avg_score + move_bonus
        if total > best_group_score:
            best_group_score = total
            best_seed = cand
            best_r = float(np.median([m["r"] for m in matches]))

    if best_seed is None or best_group_score < 0.85:
        return None

    # Prefer a seed frame where candidate is closest to median outer radius (reduces blur offset)
    cx, cy = float(best_seed["cx"]), float(best_seed["cy"])
    # Optional concentric inner-sleeve refinement near the detected outer plate center
    g = grays[int(best_seed["pos"])]
    sub_r = int(best_r * 0.45)
    sx0, sy0 = max(0, int(cx - sub_r)), max(0, int(cy - sub_r))
    sx1, sy1 = min(w, int(cx + sub_r)), min(h, int(cy + sub_r))
    sub = g[sy0:sy1, sx0:sx1]
    if sub.shape[0] >= 40 and sub.shape[1] >= 40:
        inner = cv2.HoughCircles(
            cv2.GaussianBlur(sub, (5, 5), 1.0),
            cv2.HOUGH_GRADIENT,
            dp=1.2,
            minDist=18,
            param1=100,
            param2=22,
            minRadius=max(6, int(best_r * 0.06)),
            maxRadius=max(16, int(best_r * 0.22)),
        )
        if inner is not None:
            best_ic = min(
                inner[0],
                key=lambda ic: np.hypot((sx0 + float(ic[0])) - cx, (sy0 + float(ic[1])) - cy),
            )
            icx, icy = sx0 + float(best_ic[0]), sy0 + float(best_ic[1])
            if np.hypot(icx - cx, icy - cy) <= best_r * 0.20:
                cx, cy = icx, icy

    return (
        int(best_seed["pos"]),
        (cx, cy),
        best_r,
        round(float(best_group_score), 3),
    )


def apply_plate_occlusion_check(
    frames: List[FrameData],
    plate_radius_norm_w: float,
    img_w: int,
    img_h: int,
) -> int:
    """
    Detect landmarks hidden behind the tracked circular bumper plate!
    MediaPipe often predicts 'measured' visibility > 0.90 right through a solid
    45 lb bumper plate. Downgrade face landmarks (nose/ear) strictly inside the
    plate circle to 'missing' (so eye gaze reports cannot_assess honestly), and
    downgrade shoulder/elbow inside the plate circle to 'estimated'.
    Returns count of frames where occlusion was flagged.
    """
    if plate_radius_norm_w <= 0.02:
        return 0
    r_px = plate_radius_norm_w * img_w
    flagged = 0

    for f in frames:
        bp = f.barbell
        if bp.source == "missing" or bp.x is None or bp.y is None:
            continue
        bx, by = bp.x * img_w, bp.y * img_h
        frame_flagged = False

        for face_key in ("nose", "ear"):
            lm = f.landmarks.get(face_key)
            if lm and lm.source != "missing" and lm.x is not None and lm.y is not None:
                dist = float(np.hypot(lm.x * img_w - bx, lm.y * img_h - by))
                if dist < r_px * 0.92:
                    f.landmarks[face_key] = Point2D(
                        x=None,
                        y=None,
                        confidence=round(min(lm.confidence, 0.15), 3),
                        source="missing",
                    )
                    frame_flagged = True

        for body_key in ("shoulder", "elbow"):
            lm = f.landmarks.get(body_key)
            if lm and lm.source == "measured" and lm.x is not None and lm.y is not None:
                dist = float(np.hypot(lm.x * img_w - bx, lm.y * img_h - by))
                if dist < r_px * 0.95:
                    lm.source = "estimated"
                    lm.confidence = round(min(lm.confidence, 0.40), 3)
                    frame_flagged = True

        if frame_flagged:
            flagged += 1
    return flagged


def _fill_short_bar_gaps(points: List[Point2D], max_gap: int = 6) -> List[Point2D]:
    out = [p.model_copy() for p in points]
    n = len(out)
    i = 0
    while i < n:
        if out[i].source == "measured":
            i += 1
            continue
        start = i - 1
        while i < n and out[i].source != "measured":
            i += 1
        end = i
        gap_len = end - start - 1
        if 0 <= start and end < n and 1 <= gap_len <= max_gap:
            p0, p1 = out[start], out[end]
            if p0.x is not None and p0.y is not None and p1.x is not None and p1.y is not None:
                for k in range(1, gap_len + 1):
                    t = k / (gap_len + 1)
                    out[start + k] = Point2D(
                        x=round(p0.x + t * (p1.x - p0.x), 5),
                        y=round(p0.y + t * (p1.y - p0.y), 5),
                        confidence=round(min(p0.confidence, p1.confidence) * 0.65, 3),
                        source="estimated",
                    )
    return out


def track_barbell(
    video_path: Path,
    frames: List[FrameData],
    seed_norm: Optional[Dict] = None,
    progress_cb=None,
) -> Tuple[Literal["auto_tracked", "user_seeded", "low_confidence", "not_found"], float, float, Optional[Dict]]:
    """
    Track the barbell end/plate center across all sampled frames.
    Never silently substitutes shoulder landmarks as the barbell!
    Mutates frames[i].barbell in place.
    Returns (status, coverage_ratio, measured_ratio, used_seed_info).
    """
    if not frames:
        return "not_found", 0.0, 0.0, None

    if progress_cb:
        progress_cb(60, "Loading frames for barbell plate tracking...")
    indices = [f.frame_index for f in frames]
    grays, w, h = _load_sampled_gray_frames(video_path, indices)

    shoulder_xy: List[Optional[Tuple[float, float]]] = []
    for f in frames:
        sh = f.landmarks.get("shoulder")
        if sh and sh.x is not None and sh.y is not None:
            shoulder_xy.append((sh.x * w, sh.y * h))
        else:
            shoulder_xy.append(None)

    used_seed: Optional[Dict] = None
    plate_r_px = 48.0
    if seed_norm and "x" in seed_norm and "y" in seed_norm:
        # Map frame_index to nearest sampled position
        target_fi = int(seed_norm.get("frame_index", indices[0]))
        start_pos = int(np.argmin([abs(fi - target_fi) for fi in indices]))
        seed_xy = (float(seed_norm["x"]) * w, float(seed_norm["y"]) * h)
        mode: Literal["auto_tracked", "user_seeded"] = "user_seeded"
        plate_r_px = float(seed_norm.get("plate_radius_norm", 0.12)) * w
        used_seed = {
            "x": round(float(seed_norm["x"]), 4),
            "y": round(float(seed_norm["y"]), 4),
            "frame_index": indices[start_pos],
            "source": "user_seeded",
            "plate_radius_norm": round(plate_r_px / float(w), 4),
        }
    else:
        if progress_cb:
            progress_cb(66, "Detecting barbell plate center...")
        found = _auto_detect_bar_seed(grays, frames, w, h)
        if found is None:
            for f in frames:
                f.barbell = Point2D(source="missing", confidence=0.0)
            return "not_found", 0.0, 0.0, None
        start_pos, seed_xy, plate_r_px, detect_score = found
        mode = "auto_tracked"
        used_seed = {
            "x": round(seed_xy[0] / float(w), 4),
            "y": round(seed_xy[1] / float(h), 4),
            "frame_index": indices[start_pos],
            "source": "auto_detected",
            "detect_score": detect_score,
            "plate_radius_norm": round(plate_r_px / float(w), 4),
        }

    if progress_cb:
        progress_cb(72, "Tracking barbell path with optical flow...")

    # Use a wider template patch spanning endcap + inner plate for stable tracking
    t_half = int(np.clip(plate_r_px * 0.28, 22, 48))
    lock_r = plate_r_px if mode == "auto_tracked" else None
    fwd = _track_direction(grays, start_pos, seed_xy, step=1, template_half=t_half, shoulder_xy_list=shoulder_xy, plate_r_px=lock_r)
    bwd = _track_direction(grays, start_pos, seed_xy, step=-1, template_half=t_half, shoulder_xy_list=shoulder_xy, plate_r_px=lock_r)
    combined_map = {**bwd, **fwd}

    raw_series = [combined_map.get(i, Point2D(source="missing", confidence=0.0)) for i in range(len(frames))]
    filled_series = _fill_short_bar_gaps(raw_series, max_gap=6)

    for f, pt in zip(frames, filled_series):
        f.barbell = pt

    measured_count = sum(1 for p in filled_series if p.source == "measured")
    covered_count = sum(1 for p in filled_series if p.source in ("measured", "estimated"))
    coverage = covered_count / float(len(frames))
    measured_ratio = measured_count / float(len(frames))

    if coverage < 0.45:
        status: Literal["auto_tracked", "user_seeded", "low_confidence", "not_found"] = "low_confidence"
    else:
        status = mode
        # Only run plate occlusion downgrade when the plate is actually tracked reliably!
        occ_count = apply_plate_occlusion_check(frames, plate_r_px / float(w), w, h)
        if used_seed is not None:
            used_seed["occluded_frames"] = occ_count

    return status, round(coverage, 3), round(measured_ratio, 3), used_seed
