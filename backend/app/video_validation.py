from __future__ import annotations
from pathlib import Path
from typing import Tuple
import cv2
from .config import ALLOWED_EXTENSIONS, MAX_UPLOAD_MB, MAX_VIDEO_SECONDS


class VideoValidationError(ValueError):
    pass


def validate_video_file(path: Path, original_filename: str) -> Tuple[int, int, float, int]:
    """Return (width, height, fps, total_frames) or raise VideoValidationError."""
    ext = Path(original_filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise VideoValidationError(
            f"Unsupported format '{ext or 'unknown'}'. Supported formats: "
            + ", ".join(sorted(ALLOWED_EXTENSIONS))
        )

    size_mb = path.stat().st_size / (1024 * 1024)
    if size_mb == 0:
        raise VideoValidationError("Uploaded video file is empty.")
    if size_mb > MAX_UPLOAD_MB:
        raise VideoValidationError(
            f"File size ({size_mb:.1f} MB) exceeds the {MAX_UPLOAD_MB} MB limit."
        )

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise VideoValidationError(
            "Could not decode this video file. Please upload a standard H.264 MP4, MOV, or WebM clip."
        )
    try:
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

        if width <= 0 or height <= 0:
            raise VideoValidationError("Video has invalid dimensions.")
        if fps <= 0.1 or fps > 240:
            fps = 30.0  # fallback for WebM streams lacking header fps

        # Validate at least a few frames are actually readable
        ok, frame = cap.read()
        if not ok or frame is None:
            raise VideoValidationError("Video contains no readable frames.")

        if total_frames <= 0:
            # Count frames manually for VFR/WebM clips missing frame count metadata
            count = 1
            while True:
                ok_n, _ = cap.read()
                if not ok_n:
                    break
                count += 1
            total_frames = count

        duration_sec = total_frames / fps
        if duration_sec < 1.0:
            raise VideoValidationError(
                f"Video is too short ({duration_sec:.1f}s). Please upload at least 1 second showing a squat rep."
            )
        if duration_sec > MAX_VIDEO_SECONDS:
            raise VideoValidationError(
                f"Video duration ({duration_sec:.1f}s) exceeds the {MAX_VIDEO_SECONDS:.0f}s limit. Trim to one set and retry."
            )
        return width, height, fps, total_frames
    finally:
        cap.release()
