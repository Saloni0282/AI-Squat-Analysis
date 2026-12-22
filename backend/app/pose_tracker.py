from __future__ import annotations
from pathlib import Path
from typing import Dict, List, Literal, Optional, Tuple
import cv2
import mediapipe as mp
import numpy as np

from .config import MAX_ANALYSIS_FPS, MAX_FRAME_WIDTH
from .models import FrameData, Point2D

# MediaPipe BlazePose landmark indices
MP_IDX = {
    "nose": 0,
    "left_ear": 7,
    "right_ear": 8,
    "left_shoulder": 11,
    "right_shoulder": 12,
    "left_elbow": 13,
    "right_elbow": 14,
    "left_wrist": 15,
    "right_wrist": 16,
    "left_hip": 23,
    "right_hip": 24,
    "left_knee": 25,
    "right_knee": 26,
    "left_ankle": 27,
    "right_ankle": 28,
    "left_heel": 29,
    "right_heel": 30,
    "left_toe": 31,
    "right_toe": 32,
}

CANONICAL_KEYS = ["nose", "ear", "shoulder", "elbow", "wrist", "hip", "knee", "ankle", "heel", "toe"]


def _in_frame(x: float, y: float, margin: float = 0.015) -> bool:
    return margin <= x <= (1.0 - margin) and margin <= y <= (1.0 - margin)


def _interpolate_short_gaps(points: List[Point2D], max_gap: int = 6) -> List[Point2D]:
    """Fill short missing gaps via linear interpolation and mark them 'estimated'."""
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
                        confidence=round(min(p0.confidence, p1.confidence) * 0.7, 3),
                        source="estimated",
                    )
    return out


def extract_pose_frames(
    video_path: Path,
    orig_fps: float,
    min_visibility: float = 0.45,
    progress_cb=None,
) -> Tuple[List[FrameData], Dict[str, float]]:
    """
    Run MediaPipe Pose on sampled frames and compute background camera motion.
    Returns (frames, summary_stats).
    """
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError("Failed to open video for pose tracking.")

    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    frame_step = max(1, int(round(orig_fps / MAX_ANALYSIS_FPS))) if orig_fps > MAX_ANALYSIS_FPS else 1
    analyzed_fps = orig_fps / frame_step

    raw_left_vis: List[float] = []
    raw_right_vis: List[float] = []
    raw_records: List[Dict] = []
    prev_gray: Optional[np.ndarray] = None

    # Support legacy mp.solutions.pose API
    if not hasattr(mp, "solutions") or not hasattr(mp.solutions, "pose"):
        cap.release()
        raise RuntimeError(
            "Installed MediaPipe version does not expose mp.solutions.pose. "
            "Install mediapipe>=0.10.14,<0.10.22."
        )

    pose_ctx = mp.solutions.pose.Pose(
        static_image_mode=False,
        model_complexity=1,
        smooth_landmarks=True,
        enable_segmentation=False,
        min_detection_confidence=0.5,
        min_tracking_confidence=0.5,
    )

    try:
        idx = 0
        sampled_idx = 0
        while True:
            ok, frame_bgr = cap.read()
            if not ok:
                break
            if idx % frame_step != 0:
                idx += 1
                continue

            h, w = frame_bgr.shape[:2]
            if w > MAX_FRAME_WIDTH:
                scale = MAX_FRAME_WIDTH / float(w)
                proc_bgr = cv2.resize(frame_bgr, (MAX_FRAME_WIDTH, int(h * scale)), interpolation=cv2.INTER_AREA)
            else:
                proc_bgr = frame_bgr

            gray = cv2.cvtColor(proc_bgr, cv2.COLOR_BGR2GRAY)
            cam_motion = _estimate_camera_motion(prev_gray, gray)
            prev_gray = gray

            rgb = cv2.cvtColor(proc_bgr, cv2.COLOR_BGR2RGB)
            res = pose_ctx.process(rgb)

            lms = {}
            l_vis_sum = 0.0
            r_vis_sum = 0.0
            if res.pose_landmarks:
                pl = res.pose_landmarks.landmark
                for name, mp_i in MP_IDX.items():
                    lm = pl[mp_i]
                    lms[name] = (float(lm.x), float(lm.y), float(lm.visibility))
                for k in ["shoulder", "hip", "knee", "ankle", "heel", "toe"]:
                    l_vis_sum += lms[f"left_{k}"][2]
                    r_vis_sum += lms[f"right_{k}"][2]
                raw_left_vis.append(l_vis_sum / 6.0)
                raw_right_vis.append(r_vis_sum / 6.0)

            raw_records.append(
                {
                    "frame_index": idx,
                    "timestamp_sec": idx / orig_fps,
                    "camera_motion_ratio": cam_motion,
                    "raw_lms": lms,
                }
            )
            sampled_idx += 1
            if progress_cb and total_frames > 0 and sampled_idx % 5 == 0:
                pct = 12 + int(42 * min(1.0, idx / float(total_frames)))
                progress_cb(pct, f"Tracking body landmarks ({idx}/{total_frames} frames)...")
            idx += 1
    finally:
        pose_ctx.close()
        cap.release()

    if not raw_records:
        raise RuntimeError("No frames could be processed from the uploaded video.")

    avg_l = float(np.mean(raw_left_vis)) if raw_left_vis else 0.0
    avg_r = float(np.mean(raw_right_vis)) if raw_right_vis else 0.0
    dominant_side: Literal["left", "right"] = "left" if avg_l >= avg_r else "right"

    # Build canonical landmark timelines for the near-side profile
    key_series: Dict[str, List[Point2D]] = {k: [] for k in CANONICAL_KEYS}
    shoulder_width_ratios: List[float] = []
    side_view_flags: List[bool] = []
    facing_votes: List[float] = []
    clipped_count = 0
    foot_vis_count = 0

    for rec in raw_records:
        raw_lms = rec["raw_lms"]
        if not raw_lms:
            for k in CANONICAL_KEYS:
                key_series[k].append(Point2D(source="missing"))
            side_view_flags.append(True)
            continue

        # Side-view check: compare shoulder horizontal span to torso vertical height
        ls = raw_lms.get("left_shoulder")
        rs = raw_lms.get("right_shoulder")
        lh = raw_lms.get("left_hip")
        rh = raw_lms.get("right_hip")
        is_side = True
        if ls and rs and lh and rh and min(ls[2], rs[2], lh[2], rh[2]) > 0.35:
            sh_mid_y = (ls[1] + rs[1]) / 2.0
            hp_mid_y = (lh[1] + rh[1]) / 2.0
            torso_h = max(abs(hp_mid_y - sh_mid_y), 1e-4)
            sh_span_x = abs(ls[0] - rs[0])
            ratio = sh_span_x / torso_h
            shoulder_width_ratios.append(ratio)
            is_side = ratio <= 0.65
        side_view_flags.append(is_side)

        # Canonical point extraction for dominant near-side
        frame_clipped = False
        for k in CANONICAL_KEYS:
            src_name = k if k == "nose" else f"{dominant_side}_{k}"
            raw_pt = raw_lms.get(src_name)
            if raw_pt is None:
                key_series[k].append(Point2D(source="missing"))
                continue
            x, y, vis = raw_pt
            in_bounds = _in_frame(x, y, margin=0.01)
            if k in ("shoulder", "hip", "knee", "ankle", "heel", "toe") and not in_bounds and vis > 0.3:
                frame_clipped = True
            if in_bounds and vis >= min_visibility:
                key_series[k].append(
                    Point2D(x=round(x, 5), y=round(y, 5), confidence=round(vis, 3), source="measured")
                )
            elif in_bounds and vis >= 0.25:
                key_series[k].append(
                    Point2D(x=round(x, 5), y=round(y, 5), confidence=round(vis, 3), source="estimated")
                )
            else:
                key_series[k].append(Point2D(x=None, y=None, confidence=round(vis, 3), source="missing"))

        if frame_clipped:
            clipped_count += 1

        heel_pt = key_series["heel"][-1]
        toe_pt = key_series["toe"][-1]
        if heel_pt.source in ("measured", "estimated") and toe_pt.source in ("measured", "estimated"):
            foot_vis_count += 1
            if heel_pt.x is not None and toe_pt.x is not None:
                dx = toe_pt.x - heel_pt.x
                if abs(dx) > 0.015:
                    facing_votes.append(dx)
        else:
            nose_pt = key_series["nose"][-1]
            ear_pt = key_series["ear"][-1]
            if (
                nose_pt.source == "measured"
                and ear_pt.source == "measured"
                and nose_pt.x is not None
                and ear_pt.x is not None
            ):
                dx = nose_pt.x - ear_pt.x
                if abs(dx) > 0.01:
                    facing_votes.append(dx)

    # Interpolate short gaps (<= 6 sampled frames) explicitly labeled as 'estimated'
    for k in CANONICAL_KEYS:
        key_series[k] = _interpolate_short_gaps(key_series[k], max_gap=6)

    frames: List[FrameData] = []
    for i, rec in enumerate(raw_records):
        lm_map = {k: key_series[k][i] for k in CANONICAL_KEYS}
        # Midfoot = halfway between heel and toe (ref p. 8, Figure 2-6)
        heel = lm_map["heel"]
        toe = lm_map["toe"]
        mid_x: Optional[float] = None
        mid_src: Literal["measured", "estimated", "missing"] = "missing"
        if heel.x is not None and toe.x is not None:
            mid_x = round((heel.x + toe.x) / 2.0, 5)
            mid_src = "measured" if (heel.source == "measured" and toe.source == "measured") else "estimated"
        elif lm_map["ankle"].x is not None:
            # Fallback to ankle only as an explicit estimate!
            mid_x = round(lm_map["ankle"].x, 5)
            mid_src = "estimated"

        frames.append(
            FrameData(
                frame_index=rec["frame_index"],
                timestamp_sec=round(rec["timestamp_sec"], 4),
                landmarks=lm_map,
                midfoot_x=mid_x,
                midfoot_source=mid_src,
                camera_motion_ratio=round(rec["camera_motion_ratio"], 5),
                is_side_view_frame=side_view_flags[i],
            )
        )

    facing: Literal["left", "right", "unknown"] = "unknown"
    if facing_votes:
        facing = "right" if float(np.median(facing_votes)) >= 0 else "left"

    mean_sh_ratio = float(np.median(shoulder_width_ratios)) if shoulder_width_ratios else 0.0
    # Convert torso-width ratio to a friendly 0..1 side-view score (<=0.40 => ~1.0, >=1.0 => ~0.0)
    side_view_score = float(np.clip(1.0 - max(0.0, mean_sh_ratio - 0.35) / 0.65, 0.0, 1.0))

    stats = {
        "analyzed_fps": analyzed_fps,
        "dominant_side": dominant_side,
        "facing_direction": facing,
        "side_view_score": round(side_view_score, 3),
        "likely_side_view": mean_sh_ratio <= 0.65 if shoulder_width_ratios else True,
        "shoulder_width_ratio": round(mean_sh_ratio, 3),
        "clipped_ratio": round(clipped_count / float(len(frames)), 3),
        "foot_visible_ratio": round(foot_vis_count / float(len(frames)), 3),
    }
    return frames, stats


def _estimate_camera_motion(prev_gray: Optional[np.ndarray], curr_gray: np.ndarray) -> float:
    """
    Estimate global frame-to-frame camera shake/pan using optical flow on outer
    background strips (avoiding the moving lifter in the center).
    Returns median displacement normalized by frame width.
    """
    if prev_gray is None or prev_gray.shape != curr_gray.shape:
        return 0.0
    h, w = curr_gray.shape[:2]
    mask = np.zeros_like(curr_gray)
    # Use top/left/right border bands likely to be static background
    bw = max(16, int(w * 0.22))
    bh = max(16, int(h * 0.16))
    mask[:, :bw] = 255
    mask[:, w - bw :] = 255
    mask[:bh, :] = 255

    pts = cv2.goodFeaturesToTrack(prev_gray, maxCorners=80, qualityLevel=0.04, minDistance=12, mask=mask)
    if pts is None or len(pts) < 6:
        return 0.0

    nxt, status, _ = cv2.calcOpticalFlowPyrLK(prev_gray, curr_gray, pts, None, winSize=(15, 15), maxLevel=2)
    if nxt is None or status is None:
        return 0.0
    good_prev = pts[status.flatten() == 1]
    good_next = nxt[status.flatten() == 1]
    if len(good_prev) < 5:
        return 0.0
    disp = np.linalg.norm(good_next - good_prev, axis=1)
    return float(np.median(disp)) / max(float(w), 1.0)
