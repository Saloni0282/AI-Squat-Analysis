from __future__ import annotations
from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import traceback
from typing import Any, Dict, Optional
import uuid

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from .barbell_tracker import track_barbell
from .biomechanics import (
    annotate_frame_angles,
    build_quality_report,
    compute_reps_and_phases,
    segment_reps,
)
from .coaching_agent import build_summary
from .config import (
    ALLOWED_EXTENSIONS,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    JOBS_DIR,
    MAX_UPLOAD_MB,
    MAX_VIDEO_SECONDS,
    RECORDING_TIPS,
    UPLOADS_DIR,
)
from .models import AnalysisResult, JobStatusResponse, VideoMetadata
from .pose_tracker import extract_pose_frames
from .skill_evaluator import evaluate_against_skill
from .skill_loader import load_skill_raw, load_skill_yaml, save_skill_yaml
from .video_validation import VideoValidationError, validate_video_file

app = FastAPI(title="SquatCheck AI — Document-Grounded Squat Analysis API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory job registry (also persisted to backend/data/jobs/<id>.json!)
_JOBS_LOCK = threading.Lock()
_JOBS: Dict[str, Dict[str, Any]] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _job_json_path(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.json"


def _set_job(job_id: str, **updates: Any) -> None:
    with _JOBS_LOCK:
        _JOBS.setdefault(job_id, {"job_id": job_id})
        _JOBS[job_id].update(updates)


def _get_job(job_id: str) -> Optional[Dict[str, Any]]:
    with _JOBS_LOCK:
        if job_id in _JOBS:
            return dict(_JOBS[job_id])
    # Fallback to disk if server restarted
    p = _job_json_path(job_id)
    if p.exists():
        res = AnalysisResult.model_validate_json(p.read_text(encoding="utf-8"))
        return {
            "job_id": job_id,
            "status": "completed",
            "progress_pct": 100,
            "stage_message": "Analysis complete",
            "error": None,
            "result": res,
        }
    return None


def _find_video_path(job_id: str) -> Optional[Path]:
    for ext in ALLOWED_EXTENSIONS:
        cand = UPLOADS_DIR / f"{job_id}{ext}"
        if cand.exists():
            return cand
    return None


def _disclosures() -> list[str]:
    mode = f"Gemini phrasing ({GEMINI_MODEL})" if GEMINI_API_KEY else "Deterministic rule-grounded phrasing (no LLM key configured)"
    return [
        "No pre-made results are used — every uploaded video runs through live pose tracking, barbell tracking, and skill evaluation.",
        f"Coaching phrasing mode: {mode}. Deterministic verdicts are always computed directly from skills/squat_rules.yaml.",
        "Heuristic numeric tolerances (e.g., ROM drift ratio, back-angle band) are clearly tagged as prototype heuristics because the reference PDF is largely qualitative.",
        "Joint-center pose points approximate surface landmarks (e.g., shorts crease B and patella top A in ref p. 2).",
        "Barbell tracking uses OpenCV circle detection + optical flow (never silently substituted with shoulder coordinates). You can click the bar end to re-seed tracking if auto-detection misses.",
    ]


def _run_analysis_pipeline(job_id: str, video_path: Path, original_filename: str) -> None:
    try:
        _set_job(job_id, status="validating", progress_pct=5, stage_message="Validating video format, size, and duration...")
        width, height, fps, total_frames = validate_video_file(video_path, original_filename)
        size_mb = round(video_path.stat().st_size / (1024 * 1024), 2)

        skill = load_skill_yaml()
        gates = skill.get("quality_gates", {})
        min_vis = float(gates.get("min_landmark_visibility", 0.45))

        def progress_cb(pct: int, msg: str) -> None:
            _set_job(job_id, progress_pct=pct, stage_message=msg)

        _set_job(job_id, status="pose_tracking", progress_pct=12, stage_message="Running MediaPipe pose landmark tracking...")
        frames, pose_stats = extract_pose_frames(video_path, fps, min_visibility=min_vis, progress_cb=progress_cb)

        meta = VideoMetadata(
            filename=original_filename,
            width=width,
            height=height,
            fps=round(fps, 2),
            analyzed_fps=round(float(pose_stats["analyzed_fps"]), 2),
            total_frames=total_frames,
            analyzed_frames=len(frames),
            duration_sec=round(total_frames / fps, 2),
            file_size_mb=size_mb,
            dominant_side=pose_stats["dominant_side"],
            facing_direction=pose_stats["facing_direction"],
        )

        _set_job(job_id, status="barbell_tracking", progress_pct=58, stage_message="Tracking barbell plate center...")
        bar_status, bar_cov, bar_meas, used_seed = track_barbell(video_path, frames, seed_norm=None, progress_cb=progress_cb)

        _set_job(job_id, status="biomechanics", progress_pct=82, stage_message="Segmenting repetitions and computing biomechanics...")
        annotate_frame_angles(frames, meta)
        rep_spans = segment_reps(
            frames,
            analyzed_fps=meta.analyzed_fps,
            min_rep_hip_drop_ratio=float(gates.get("min_rep_hip_drop_ratio", 0.08)),
        )
        reps = compute_reps_and_phases(frames, meta, rep_spans)
        quality = build_quality_report(frames, pose_stats, bar_status, bar_cov, bar_meas, reps, gates)

        _set_job(job_id, status="assessing", progress_pct=92, stage_message="Evaluating findings against skills/squat_rules.yaml...")
        findings = evaluate_against_skill(skill, meta, quality, reps)
        _, skill_md = load_skill_raw()
        summary = build_summary(findings, len(reps), quality, str(skill.get("version", "1.0.0")), skill_md)

        now = _now_iso()
        result = AnalysisResult(
            job_id=job_id,
            created_at=now,
            updated_at=now,
            video_metadata=meta,
            quality=quality,
            reps=reps,
            findings=findings,
            summary=summary,
            frames=frames,
            bar_seed=used_seed,
            disclosures=_disclosures(),
        )
        _job_json_path(job_id).write_text(result.model_dump_json(), encoding="utf-8")
        # Persist pose_stats alongside for fast reassess/retrack
        (JOBS_DIR / f"{job_id}.stats.json").write_text(json.dumps(pose_stats), encoding="utf-8")

        _set_job(job_id, status="completed", progress_pct=100, stage_message="Analysis complete", result=result, error=None)
    except VideoValidationError as exc:
        _set_job(job_id, status="failed", progress_pct=0, stage_message="Validation failed", error=str(exc))
    except Exception as exc:
        traceback.print_exc()
        _set_job(job_id, status="failed", progress_pct=0, stage_message="Processing error", error=str(exc))


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {"status": "ok", "coaching_mode": "gemini_grounded" if GEMINI_API_KEY else "deterministic_local"}


@app.get("/api/config")
def get_config() -> Dict[str, Any]:
    skill = load_skill_yaml()
    return {
        "supported_formats": sorted(ALLOWED_EXTENSIONS),
        "max_upload_mb": MAX_UPLOAD_MB,
        "max_video_seconds": MAX_VIDEO_SECONDS,
        "recording_tips": RECORDING_TIPS,
        "coaching_mode": "gemini_grounded" if GEMINI_API_KEY else "deterministic_local",
        "gemini_model": GEMINI_MODEL if GEMINI_API_KEY else None,
        "skill_name": skill.get("skill_name"),
        "skill_version": skill.get("version"),
        "rule_count": len(skill.get("rules", [])),
    }


@app.get("/api/skill")
def get_skill() -> Dict[str, Any]:
    yaml_text, md_text = load_skill_raw()
    parsed = load_skill_yaml()
    return {"yaml": yaml_text, "markdown": md_text, "parsed": parsed}


class UpdateSkillBody(BaseModel):
    yaml: str


@app.put("/api/skill")
def update_skill(body: UpdateSkillBody) -> Dict[str, Any]:
    try:
        parsed = save_skill_yaml(body.yaml)
        return {"ok": True, "parsed": parsed, "rule_count": len(parsed.get("rules", []))}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid skill YAML: {exc}") from exc


@app.post("/api/analyze")
async def analyze_video(file: UploadFile = File(...)) -> Dict[str, Any]:
    original_filename = file.filename or "upload.mp4"
    ext = Path(original_filename).suffix.lower() or ".mp4"
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format '{ext}'. Supported: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    job_id = uuid.uuid4().hex[:12]
    dest = UPLOADS_DIR / f"{job_id}{ext}"
    max_bytes = MAX_UPLOAD_MB * 1024 * 1024
    written = 0
    try:
        with open(dest, "wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    out.close()
                    dest.unlink(missing_ok=True)
                    raise HTTPException(status_code=413, detail=f"File exceeds {MAX_UPLOAD_MB} MB limit.")
                out.write(chunk)
    except HTTPException:
        raise
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"Upload failed: {exc}") from exc

    _set_job(job_id, status="queued", progress_pct=2, stage_message="Queued for analysis...", error=None, result=None)
    worker = threading.Thread(target=_run_analysis_pipeline, args=(job_id, dest, original_filename), daemon=True)
    worker.start()
    return {"job_id": job_id, "status": "queued"}


@app.get("/api/jobs/{job_id}", response_model=JobStatusResponse)
def get_job_status(job_id: str) -> JobStatusResponse:
    job = _get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return JobStatusResponse(
        job_id=job_id,
        status=job["status"],
        progress_pct=job["progress_pct"],
        stage_message=job["stage_message"],
        error=job.get("error"),
        result=job.get("result"),
    )


@app.get("/api/jobs/{job_id}/video")
def stream_video(job_id: str, request: Request):
    """Stream uploaded video with HTTP Range support so seeking works smoothly."""
    path = _find_video_path(job_id)
    if not path:
        raise HTTPException(status_code=404, detail="Video not found.")
    ext = path.suffix.lower()
    mime = {
        ".mp4": "video/mp4",
        ".m4v": "video/mp4",
        ".mov": "video/quicktime",
        ".webm": "video/webm",
        ".avi": "video/x-msvideo",
    }.get(ext, "application/octet-stream")

    file_size = path.stat().st_size
    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(path, media_type=mime)

    try:
        range_val = range_header.strip().lower().replace("bytes=", "")
        start_s, end_s = range_val.split("-")
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else file_size - 1
        end = min(end, file_size - 1)
        length = end - start + 1
    except Exception:
        return FileResponse(path, media_type=mime)

    def iter_bytes():
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(64 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(
        iter_bytes(),
        status_code=206,
        media_type=mime,
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(length),
        },
    )


@app.post("/api/jobs/{job_id}/reassess")
def reassess_job(job_id: str) -> Dict[str, Any]:
    """Reload skills/squat_rules.yaml live and re-score without re-tracking video!"""
    job = _get_job(job_id)
    if not job or job.get("result") is None:
        raise HTTPException(status_code=404, detail="Completed job not found.")
    res: AnalysisResult = job["result"]
    skill = load_skill_yaml()
    _, skill_md = load_skill_raw()
    findings = evaluate_against_skill(skill, res.video_metadata, res.quality, res.reps)
    summary = build_summary(findings, len(res.reps), res.quality, str(skill.get("version", "1.0.0")), skill_md)

    res.findings = findings
    res.summary = summary
    res.updated_at = _now_iso()
    res.disclosures = _disclosures()
    _job_json_path(job_id).write_text(res.model_dump_json(), encoding="utf-8")
    _set_job(job_id, result=res)
    return JSONResponse(content=res.model_dump())


class RetrackBarBody(BaseModel):
    x: float
    y: float
    frame_index: int = 0


@app.post("/api/jobs/{job_id}/retrack-bar")
def retrack_bar(job_id: str, body: RetrackBarBody) -> Dict[str, Any]:
    """Re-seed barbell tracker from a user-clicked point and re-evaluate against the skill."""
    job = _get_job(job_id)
    if not job or job.get("result") is None:
        raise HTTPException(status_code=404, detail="Completed job not found.")
    video_path = _find_video_path(job_id)
    if not video_path:
        raise HTTPException(status_code=404, detail="Source video not found.")
    res: AnalysisResult = job["result"]

    bar_status, bar_cov, bar_meas, used_seed = track_barbell(
        video_path,
        res.frames,
        seed_norm={"x": body.x, "y": body.y, "frame_index": body.frame_index},
    )
    rep_spans = []
    if res.frames:
        for rep in res.reps:
            s_pos = min(range(len(res.frames)), key=lambda i: abs(res.frames[i].frame_index - rep.start_frame))
            b_pos = min(range(len(res.frames)), key=lambda i: abs(res.frames[i].frame_index - rep.bottom_frame))
            e_pos = min(range(len(res.frames)), key=lambda i: abs(res.frames[i].frame_index - rep.end_frame))
            rep_spans.append((s_pos, b_pos, e_pos))

    skill = load_skill_yaml()
    gates = skill.get("quality_gates", {})
    stats_path = JOBS_DIR / f"{job_id}.stats.json"
    pose_stats = json.loads(stats_path.read_text(encoding="utf-8")) if stats_path.exists() else {
        "likely_side_view": res.quality.likely_side_view,
        "side_view_score": res.quality.side_view_score,
        "clipped_ratio": res.quality.framing_clipped_frames_ratio,
        "foot_visible_ratio": res.quality.foot_visible_ratio,
    }
    res.reps = compute_reps_and_phases(res.frames, res.video_metadata, rep_spans)
    res.quality = build_quality_report(res.frames, pose_stats, bar_status, bar_cov, bar_meas, res.reps, gates)
    res.findings = evaluate_against_skill(skill, res.video_metadata, res.quality, res.reps)
    _, skill_md = load_skill_raw()
    res.summary = build_summary(res.findings, len(res.reps), res.quality, str(skill.get("version", "1.0.0")), skill_md)
    res.bar_seed = used_seed
    res.updated_at = _now_iso()

    _job_json_path(job_id).write_text(res.model_dump_json(), encoding="utf-8")
    _set_job(job_id, result=res)
    return JSONResponse(content=res.model_dump())
