from __future__ import annotations
import math
from typing import Dict, List, Literal, Optional, Tuple
import numpy as np

from .models import FrameData, Point2D, PointSource, QualityReport, RepMetrics, VideoMetadata


def _px(pt: Optional[Point2D], w: int, h: int) -> Optional[Tuple[float, float]]:
    if pt is None or pt.x is None or pt.y is None or pt.source == "missing":
        return None
    return (pt.x * w, pt.y * h)


def _worst_source(*sources: PointSource) -> PointSource:
    if any(s == "missing" for s in sources):
        return "missing"
    if any(s == "estimated" for s in sources):
        return "estimated"
    return "measured"


def _dist(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _angle_between_deg(a: Tuple[float, float], vertex: Tuple[float, float], c: Tuple[float, float]) -> float:
    v1 = (a[0] - vertex[0], a[1] - vertex[1])
    v2 = (c[0] - vertex[0], c[1] - vertex[1])
    n1 = math.hypot(*v1)
    n2 = math.hypot(*v2)
    if n1 < 1e-5 or n2 < 1e-5:
        return 0.0
    cos_t = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)))
    return math.degrees(math.acos(cos_t))


def _moving_avg(vals: np.ndarray, window: int) -> np.ndarray:
    if window <= 1 or len(vals) < window:
        return vals.copy()
    k = np.ones(window, dtype=float) / float(window)
    padded = np.pad(vals, (window // 2, window - 1 - window // 2), mode="edge")
    return np.convolve(padded, k, mode="valid")


def annotate_frame_angles(frames: List[FrameData], meta: VideoMetadata) -> None:
    """Populate per-frame diagnostic angles in pixel space (aspect-ratio safe!)."""
    w, h = meta.width, meta.height
    facing_sign = 1.0 if meta.facing_direction != "left" else -1.0

    for f in frames:
        sh = f.landmarks.get("shoulder")
        hp = f.landmarks.get("hip")
        kn = f.landmarks.get("knee")
        ak = f.landmarks.get("ankle")
        ear = f.landmarks.get("ear")
        nose = f.landmarks.get("nose")

        sh_p = _px(sh, w, h)
        hp_p = _px(hp, w, h)
        kn_p = _px(kn, w, h)
        ak_p = _px(ak, w, h)
        ear_p = _px(ear, w, h)
        nose_p = _px(nose, w, h)

        # Back angle: plane of torso (hip->shoulder) relative to horizontal floor (ref p. 9, Fig 2-5)
        if sh_p and hp_p:
            dx = abs(sh_p[0] - hp_p[0])
            dy = abs(hp_p[1] - sh_p[1])
            f.back_angle_deg = round(math.degrees(math.atan2(dy, max(dx, 1e-6))), 1)
        else:
            f.back_angle_deg = None

        # Hip angle: torso vs femur (ref p. 9, Fig 2-5)
        if sh_p and hp_p and kn_p:
            f.hip_angle_deg = round(_angle_between_deg(sh_p, hp_p, kn_p), 1)
        else:
            f.hip_angle_deg = None

        # Knee angle: femur vs tibia (ref p. 9, Fig 2-5)
        if hp_p and kn_p and ak_p:
            f.knee_angle_deg = round(_angle_between_deg(hp_p, kn_p, ak_p), 1)
        else:
            f.knee_angle_deg = None

        # Head pitch proxy: ear->nose relative to horizontal (- = looking down, + = looking up)
        if ear_p and nose_p:
            dx_f = (nose_p[0] - ear_p[0]) * facing_sign
            dy_f = ear_p[1] - nose_p[1]  # positive if nose is higher than ear
            if abs(dx_f) > 1.0:
                f.head_pitch_deg = round(math.degrees(math.atan2(dy_f, abs(dx_f))), 1)
            else:
                f.head_pitch_deg = None
        else:
            f.head_pitch_deg = None


def segment_reps(
    frames: List[FrameData],
    analyzed_fps: float,
    min_rep_hip_drop_ratio: float = 0.08,
) -> List[Tuple[int, int, int]]:
    """
    Detect squat repetitions from smoothed hip vertical trajectory (image y increases downward).
    Returns list of (start_pos, bottom_pos, end_pos) indices into `frames`.
    """
    n = len(frames)
    if n < 8:
        return []

    raw_y = np.array([f.landmarks["hip"].y if f.landmarks.get("hip") and f.landmarks["hip"].y is not None else np.nan for f in frames], dtype=float)
    valid_idx = np.where(~np.isnan(raw_y))[0]
    if len(valid_idx) < 8:
        return []

    # Temporarily interpolate NaNs only for rep segmentation signal
    hip_y = np.interp(np.arange(n), valid_idx, raw_y[valid_idx])
    win = max(3, int(round(analyzed_fps * 0.20)) | 1)
    smooth_y = _moving_avg(hip_y, win)

    y_min = float(np.percentile(smooth_y, 10))
    y_max = float(np.percentile(smooth_y, 95))
    total_range = y_max - y_min
    if total_range < min_rep_hip_drop_ratio:
        return []

    # A bottom position is a local maximum of smooth_y (lowest physical point!)
    min_sep = max(6, int(round(analyzed_fps * 1.1)))
    half_w = max(3, int(round(analyzed_fps * 0.4)))
    thresh_low = y_min + total_range * 0.45

    bottom_candidates: List[int] = []
    for i in range(half_w, n - half_w):
        val = smooth_y[i]
        if val < thresh_low:
            continue
        window = smooth_y[i - half_w : i + half_w + 1]
        if val >= float(np.max(window)):
            if not bottom_candidates or (i - bottom_candidates[-1]) >= min_sep:
                bottom_candidates.append(i)
            elif val > smooth_y[bottom_candidates[-1]]:
                bottom_candidates[-1] = i

    if not bottom_candidates:
        return []

    # For each bottom, find preceding standing peak (local min of y) and following standing peak
    reps: List[Tuple[int, int, int]] = []
    standing_level = y_min + total_range * 0.22

    for r_i, b_pos in enumerate(bottom_candidates):
        left_bound = bottom_candidates[r_i - 1] if r_i > 0 else 0
        right_bound = bottom_candidates[r_i + 1] if r_i + 1 < len(bottom_candidates) else n - 1

        # Search left for standing minimum
        s_pos = left_bound + int(np.argmin(smooth_y[left_bound : b_pos + 1]))
        # Tighten start to last frame near standing level before descent accelerates
        drop_from_start = smooth_y[b_pos] - smooth_y[s_pos]
        if drop_from_start < min_rep_hip_drop_ratio:
            continue
        start_thresh = smooth_y[s_pos] + drop_from_start * 0.08
        for k in range(b_pos, s_pos - 1, -1):
            if smooth_y[k] <= start_thresh:
                s_pos = k
                break

        # Search right for standing minimum
        e_pos = b_pos + int(np.argmin(smooth_y[b_pos : right_bound + 1]))
        rise_to_end = smooth_y[b_pos] - smooth_y[e_pos]
        if rise_to_end < min_rep_hip_drop_ratio * 0.7:
            # Incomplete rep at end of clip — still keep if hip rose most of the way
            if rise_to_end < min_rep_hip_drop_ratio * 0.45:
                continue
        end_thresh = smooth_y[e_pos] + max(rise_to_end, drop_from_start) * 0.08
        for k in range(b_pos, e_pos + 1):
            if smooth_y[k] <= end_thresh:
                e_pos = k
                break

        # Refine bottom_pos to exact raw maximum hip_y inside [s_pos, e_pos] where valid
        seg_raw = raw_y[s_pos : e_pos + 1]
        if np.any(~np.isnan(seg_raw)):
            refined_b = s_pos + int(np.nanargmax(seg_raw))
        else:
            refined_b = b_pos

        if smooth_y[refined_b] >= standing_level and (refined_b - s_pos) >= 2 and (e_pos - refined_b) >= 2:
            reps.append((s_pos, refined_b, e_pos))

    return reps


def compute_reps_and_phases(
    frames: List[FrameData],
    meta: VideoMetadata,
    rep_spans: List[Tuple[int, int, int]],
) -> List[RepMetrics]:
    """Label frame phases and compute biomechanics metrics per repetition."""
    w, h = meta.width, meta.height
    facing_sign = 1.0 if meta.facing_direction != "left" else -1.0

    for f in frames:
        f.phase = "standing" if rep_spans else "unknown"
        f.rep_index = None

    reps: List[RepMetrics] = []
    for idx, (s_pos, b_pos, e_pos) in enumerate(rep_spans, start=1):
        for p in range(s_pos, e_pos + 1):
            frames[p].rep_index = idx
            if p < b_pos:
                frames[p].phase = "descent"
            elif p == b_pos:
                frames[p].phase = "bottom"
            else:
                frames[p].phase = "ascent"

        bf = frames[b_pos]
        sf = frames[s_pos]
        ef = frames[e_pos]

        # Bottom dwell time: frames within 3.5% of total rep hip drop from bottom
        hip_s_y = sf.landmarks["hip"].y
        hip_b_y = bf.landmarks["hip"].y
        dwell_sec = 0.0
        if hip_s_y is not None and hip_b_y is not None and (hip_b_y - hip_s_y) > 0.03:
            band = (hip_b_y - hip_s_y) * 0.045
            in_band = [
                p
                for p in range(s_pos, e_pos + 1)
                if frames[p].landmarks["hip"].y is not None and frames[p].landmarks["hip"].y >= (hip_b_y - band)
            ]
            if len(in_band) >= 2:
                dwell_sec = max(0.0, frames[in_band[-1]].timestamp_sec - frames[in_band[0]].timestamp_sec)
                # Mark near-bottom frames
                for p in in_band:
                    frames[p].phase = "bottom"

        # 1) Depth metric at bottom (ref p. 2, Fig 2-1)
        hp = bf.landmarks.get("hip")
        kn = bf.landmarks.get("knee")
        hp_p = _px(hp, w, h)
        kn_p = _px(kn, w, h)
        depth_ratio: Optional[float] = None
        depth_femur_deg: Optional[float] = None
        depth_src: PointSource = "missing"
        if hp_p and kn_p and hp and kn:
            femur_len = max(_dist(hp_p, kn_p), 1e-4)
            # In image coords, y increases downward => hip_y - knee_y > 0 means hip is BELOW knee
            depth_ratio = round((hp_p[1] - kn_p[1]) / femur_len, 4)
            depth_femur_deg = round(math.degrees(math.atan2(hp_p[1] - kn_p[1], max(abs(hp_p[0] - kn_p[0]), 1e-4))), 1)
            depth_src = _worst_source(hp.source, kn.source)

        # 2) Back angle at bottom (ref p. 9, Fig 2-5; p. 22, Fig 2-13)
        sh = bf.landmarks.get("shoulder")
        back_bottom = bf.back_angle_deg
        back_src: PointSource = _worst_source(sh.source, hp.source) if (sh and hp and back_bottom is not None) else "missing"

        # 3) Hip drive kinematics: compare back angle at bottom vs ~35% into ascent
        early_pos = min(e_pos, b_pos + max(2, int(round((e_pos - b_pos) * 0.35))))
        early_f = frames[early_pos]
        back_delta: Optional[float] = None
        hd_src: PointSource = "missing"
        if back_bottom is not None and early_f.back_angle_deg is not None:
            back_delta = round(early_f.back_angle_deg - back_bottom, 1)
            hd_src = _worst_source(
                back_src,
                early_f.landmarks["shoulder"].source,
                early_f.landmarks["hip"].source,
            )

        # 4) Knee forward travel relative to toe at bottom (ref p. 22, Fig 2-13)
        heel = bf.landmarks.get("heel")
        toe = bf.landmarks.get("toe")
        heel_p = _px(heel, w, h)
        toe_p = _px(toe, w, h)
        knee_fwd: Optional[float] = None
        kvt_src: PointSource = "missing"
        foot_len_px: Optional[float] = None
        if heel_p and toe_p:
            foot_len_px = max(_dist(heel_p, toe_p), 12.0)
        if kn_p and toe_p and foot_len_px and kn and toe and meta.facing_direction != "unknown":
            knee_fwd = round(((kn_p[0] - toe_p[0]) * facing_sign) / foot_len_px, 3)
            kvt_src = _worst_source(kn.source, toe.source, heel.source if heel else "missing")

        # 5) Head pitch at bottom (ref pp. 23-26, Figs 2-15/2-16)
        ear = bf.landmarks.get("ear")
        nose = bf.landmarks.get("nose")
        head_pitch = bf.head_pitch_deg
        hp_src: PointSource = _worst_source(ear.source, nose.source) if (ear and nose and head_pitch is not None) else "missing"

        # 6) Bar path & midfoot alignment over the rep
        rep_frames = frames[s_pos : e_pos + 1]
        bar_pts = [f for f in rep_frames if f.barbell.source in ("measured", "estimated") and f.barbell.x is not None and f.barbell.y is not None]
        bar_cov = len(bar_pts) / float(len(rep_frames)) if rep_frames else 0.0

        bar_rom_px: Optional[float] = None
        bar_drift_px: Optional[float] = None
        bar_drift_ratio: Optional[float] = None
        bar_path_src: PointSource = "missing"

        midfoot_mean: Optional[float] = None
        midfoot_max: Optional[float] = None
        bar_mid_src: PointSource = "missing"

        if len(bar_pts) >= 4 and bar_cov >= 0.45:
            xs = [f.barbell.x * w for f in bar_pts]
            ys = [f.barbell.y * h for f in bar_pts]
            bar_rom_px = round(max(ys) - min(ys), 1)
            bar_drift_px = round(max(xs) - min(xs), 1)
            if bar_rom_px > 12.0:
                bar_drift_ratio = round(bar_drift_px / bar_rom_px, 3)
            meas_share = sum(1 for f in bar_pts if f.barbell.source == "measured") / float(len(bar_pts))
            bar_path_src = "measured" if meas_share >= 0.70 else "estimated"

            # Compute rep-level median foot length & midfoot x (foot is stationary during rep!)
            foot_lens = []
            mid_xs = []
            mid_sources = []
            for f in rep_frames:
                hp_f = _px(f.landmarks.get("heel"), w, h)
                tp_f = _px(f.landmarks.get("toe"), w, h)
                if hp_f and tp_f:
                    foot_lens.append(max(_dist(hp_f, tp_f), 12.0))
                if f.midfoot_x is not None:
                    mid_xs.append(f.midfoot_x * w)
                    mid_sources.append(f.midfoot_source)

            if mid_xs and foot_lens:
                ref_mid_x = float(np.median(mid_xs))
                ref_foot_len = float(np.median(foot_lens))
                offsets = [abs(bx - ref_mid_x) / ref_foot_len for bx in xs]
                midfoot_mean = round(float(np.mean(offsets)), 3)
                midfoot_max = round(float(np.max(offsets)), 3)
                mid_meas = sum(1 for s in mid_sources if s == "measured") / float(len(mid_sources))
                bar_mid_src = "measured" if (bar_path_src == "measured" and mid_meas >= 0.7) else "estimated"

        reps.append(
            RepMetrics(
                rep_index=idx,
                start_frame=sf.frame_index,
                start_time_sec=sf.timestamp_sec,
                bottom_frame=bf.frame_index,
                bottom_time_sec=bf.timestamp_sec,
                end_frame=ef.frame_index,
                end_time_sec=ef.timestamp_sec,
                duration_sec=round(max(0.0, ef.timestamp_sec - sf.timestamp_sec), 2),
                bottom_dwell_sec=round(dwell_sec, 2),
                depth_hip_below_knee_ratio=depth_ratio,
                depth_femur_angle_deg=depth_femur_deg,
                depth_source=depth_src,
                back_angle_bottom_deg=back_bottom,
                back_angle_source=back_src,
                back_angle_early_ascent_delta_deg=back_delta,
                hip_drive_source=hd_src,
                knee_forward_foot_lengths=knee_fwd,
                knee_vs_toe_source=kvt_src,
                head_pitch_bottom_deg=head_pitch,
                head_pitch_source=hp_src,
                bar_coverage_ratio=round(bar_cov, 3),
                bar_vertical_rom_px=bar_rom_px,
                bar_horizontal_range_px=bar_drift_px,
                bar_drift_to_rom_ratio=bar_drift_ratio,
                bar_midfoot_mean_offset_foot_lengths=midfoot_mean,
                bar_midfoot_max_offset_foot_lengths=midfoot_max,
                bar_path_source=bar_path_src,
                bar_midfoot_source=bar_mid_src,
            )
        )

    return reps


def build_quality_report(
    frames: List[FrameData],
    pose_stats: Dict,
    bar_status: Literal["auto_tracked", "user_seeded", "low_confidence", "not_found"],
    bar_coverage: float,
    bar_measured_ratio: float,
    reps: List[RepMetrics],
    gates: Dict,
) -> QualityReport:
    n = max(1, len(frames))
    good_pose = sum(
        1
        for f in frames
        if all(f.landmarks.get(k) and f.landmarks[k].source in ("measured", "estimated") for k in ("hip", "knee", "shoulder"))
    )
    pose_ratio = good_pose / float(n)
    motions = [f.camera_motion_ratio for f in frames[1:]] if len(frames) > 1 else [0.0]
    cam_avg = float(np.mean(motions))
    cam_max = float(np.percentile(motions, 95)) if motions else 0.0
    max_cam_thresh = float(gates.get("max_camera_motion_px_per_frame_ratio", 0.018))
    cam_stable = cam_avg <= max_cam_thresh * 0.60 and cam_max <= max_cam_thresh

    likely_side = bool(pose_stats.get("likely_side_view", True))
    side_score = float(pose_stats.get("side_view_score", 0.8))
    clipped_ratio = float(pose_stats.get("clipped_ratio", 0.0))
    foot_ratio = float(pose_stats.get("foot_visible_ratio", 0.0))

    warnings: List[str] = []
    notes: List[str] = []

    if pose_ratio < 0.80:
        warnings.append(
            f"Core body landmarks (shoulder, hip, knee) were visible on {pose_ratio:.0%} of frames; "
            "occluded or low-confidence frames may yield 'cannot assess' or estimated markers."
        )
    if not likely_side:
        warnings.append(
            f"Camera appears angled/front-facing rather than a side profile (side-view score {side_score:.0%}). "
            "Depth, back angle, and bar drift measurements are degraded and may be marked 'cannot assess'."
        )
    if not cam_stable:
        warnings.append(
            "Significant camera shake or pan detected. Horizontal bar drift and midfoot balance are unreliable on a moving camera."
        )
    if clipped_ratio > 0.15:
        warnings.append(
            f"{clipped_ratio:.0%} of frames have key body landmarks clipped near the frame border."
        )
    if foot_ratio < 0.50:
        warnings.append(
            "Heel/toe landmarks were often occluded or out of frame; midfoot balance and knee-vs-toe checks may be unavailable."
        )
    if bar_status in ("not_found", "low_confidence"):
        warnings.append(
            "Barbell plate center could not be tracked reliably automatically. Click the barbell end on the video to seed tracking, or re-record with better plate contrast."
        )
    if len(reps) == 0:
        warnings.append(
            "No complete squat repetition was detected. Confirm the lifter's hip drops clearly and stays visible inside the frame."
        )

    notes.append(
        "Measured landmarks come directly from high-visibility pose/optical-flow detections. Estimated landmarks are lower-confidence detections or short-gap linear interpolations (<= 6 frames)."
    )

    min_good_ratio = float(gates.get("min_good_frame_ratio", 0.60))
    if pose_ratio >= 0.80 and likely_side and cam_stable and clipped_ratio <= 0.15 and len(reps) >= 1:
        overall: Literal["good", "fair", "poor"] = "good"
    elif pose_ratio >= min_good_ratio and len(reps) >= 1:
        overall = "fair"
    else:
        overall = "poor"

    return QualityReport(
        overall_rating=overall,
        is_suitable_for_assessment=overall != "poor" and len(reps) >= 1,
        pose_good_frame_ratio=round(pose_ratio, 3),
        barbell_tracking_status=bar_status,
        barbell_coverage_ratio=bar_coverage,
        barbell_measured_ratio=bar_measured_ratio,
        side_view_score=side_score,
        likely_side_view=likely_side,
        camera_motion_avg=round(cam_avg, 4),
        camera_motion_max=round(cam_max, 4),
        camera_stable=cam_stable,
        framing_clipped_frames_ratio=clipped_ratio,
        foot_visible_ratio=foot_ratio,
        warnings=warnings,
        notes=notes,
    )
