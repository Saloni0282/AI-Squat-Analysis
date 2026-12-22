from pathlib import Path
import os
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

ROOT_DIR = Path(__file__).resolve().parents[2]
SKILLS_DIR = ROOT_DIR / "skills"
SKILL_YAML_PATH = SKILLS_DIR / "squat_rules.yaml"
SKILL_MD_PATH = SKILLS_DIR / "squat_analysis_skill.md"

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
JOBS_DIR = DATA_DIR / "jobs"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
JOBS_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".webm", ".m4v", ".avi"}
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "100"))
MAX_VIDEO_SECONDS = float(os.getenv("MAX_VIDEO_SECONDS", "90"))
MAX_ANALYSIS_FPS = float(os.getenv("MAX_ANALYSIS_FPS", "30"))
MAX_FRAME_WIDTH = int(os.getenv("MAX_FRAME_WIDTH", "960"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip()

RECORDING_TIPS = [
    "Film directly from the side (90° profile) — camera around hip height.",
    "Keep the entire body (head, shoulders, hips, knees, shoes/feet) and the barbell plate visible across the full rep.",
    "Prop the phone on a tripod, rack, or box so the frame stays steady.",
    "Ensure clear lighting and contrast around the barbell end/plate (avoid standing in front of a dark rack upright or bright backlight).",
    "Supported: MP4, MOV, WebM, M4V, AVI · up to 90s · up to 100 MB · multiple reps supported.",
]
