from __future__ import annotations
from typing import Dict, List, Literal, Optional, Any
from pydantic import BaseModel, Field

PointSource = Literal["measured", "estimated", "missing"]
RuleResult = Literal["meets_standard", "does_not_meet_standard", "cannot_assess"]
ViewAssessability = Literal["side_view", "partial_side_view", "not_side_view"]
JobState = Literal[
    "queued",
    "validating",
    "pose_tracking",
    "barbell_tracking",
    "biomechanics",
    "assessing",
    "completed",
    "failed",
]


class Point2D(BaseModel):
    x: Optional[float] = None  # normalized 0..1 of video width
    y: Optional[float] = None  # normalized 0..1 of video height
    confidence: float = 0.0
    source: PointSource = "missing"


class FrameData(BaseModel):
    frame_index: int
    timestamp_sec: float
    landmarks: Dict[str, Point2D] = Field(default_factory=dict)
    barbell: Point2D = Field(default_factory=Point2D)
    back_angle_deg: Optional[float] = None
    knee_angle_deg: Optional[float] = None
    hip_angle_deg: Optional[float] = None
    head_pitch_deg: Optional[float] = None
    midfoot_x: Optional[float] = None
    midfoot_source: PointSource = "missing"
    camera_motion_ratio: float = 0.0
    is_side_view_frame: bool = True
    phase: Literal["standing", "descent", "bottom", "ascent", "unknown"] = "unknown"
    rep_index: Optional[int] = None


class VideoMetadata(BaseModel):
    filename: str
    width: int
    height: int
    fps: float
    analyzed_fps: float
    total_frames: int
    analyzed_frames: int
    duration_sec: float
    file_size_mb: float
    dominant_side: Literal["left", "right"]
    facing_direction: Literal["left", "right", "unknown"]


class QualityReport(BaseModel):
    overall_rating: Literal["good", "fair", "poor"]
    is_suitable_for_assessment: bool
    pose_good_frame_ratio: float
    barbell_tracking_status: Literal["auto_tracked", "user_seeded", "low_confidence", "not_found"]
    barbell_coverage_ratio: float
    barbell_measured_ratio: float
    side_view_score: float  # 0..1 (1 = pure profile)
    likely_side_view: bool
    camera_motion_avg: float
    camera_motion_max: float
    camera_stable: bool
    framing_clipped_frames_ratio: float
    foot_visible_ratio: float
    warnings: List[str] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)


class RepMetrics(BaseModel):
    rep_index: int
    start_frame: int
    start_time_sec: float
    bottom_frame: int
    bottom_time_sec: float
    end_frame: int
    end_time_sec: float
    duration_sec: float
    bottom_dwell_sec: float
    # Depth: hip_y - knee_y normalized by femur length (>0 means hip below knee)
    depth_hip_below_knee_ratio: Optional[float] = None
    depth_femur_angle_deg: Optional[float] = None
    depth_source: PointSource = "missing"
    # Back angle at bottom (torso vs horizontal, deg)
    back_angle_bottom_deg: Optional[float] = None
    back_angle_source: PointSource = "missing"
    # Hip drive kinematics in early ascent (~first 35% of ascent)
    back_angle_early_ascent_delta_deg: Optional[float] = None  # + more vertical, - more horizontal
    hip_drive_source: PointSource = "missing"
    # Knee vs toe at bottom (normalized by foot length, + forward in facing dir)
    knee_forward_foot_lengths: Optional[float] = None
    knee_vs_toe_source: PointSource = "missing"
    # Head pitch at bottom (deg relative to horizontal, - looking down, + looking up)
    head_pitch_bottom_deg: Optional[float] = None
    head_pitch_source: PointSource = "missing"
    # Bar path metrics
    bar_coverage_ratio: float = 0.0
    bar_vertical_rom_px: Optional[float] = None
    bar_horizontal_range_px: Optional[float] = None
    bar_drift_to_rom_ratio: Optional[float] = None
    bar_midfoot_mean_offset_foot_lengths: Optional[float] = None
    bar_midfoot_max_offset_foot_lengths: Optional[float] = None
    bar_path_source: PointSource = "missing"
    bar_midfoot_source: PointSource = "missing"


class Finding(BaseModel):
    id: str
    scope: Literal["rep", "set"]
    rep_index: Optional[int] = None
    rule_id: str
    rule_name: str
    category: str
    view_assessability: ViewAssessability
    result: RuleResult
    source_reference_pages: List[int] = Field(default_factory=list)
    source_pdf_pages: List[int] = Field(default_factory=list)
    source_sections: List[str] = Field(default_factory=list)
    document_standard: str
    tolerance_source: Literal["prototype_heuristic", "document_explicit", "not_applicable"] = "prototype_heuristic"
    timestamp_sec: Optional[float] = None
    frame_index: Optional[int] = None
    measurement_value: Optional[float] = None
    measurement_unit: Optional[str] = None
    measurement_text: str = "No reliable measurement"
    explanation: str
    actionable_feedback: str
    uncertainty_note: str
    confidence_label: Literal["high", "medium", "low", "unavailable"] = "medium"


class AssessmentSummary(BaseModel):
    overall_headline: str
    overall_narrative: str
    reps_detected: int
    meets_count: int
    does_not_meet_count: int
    cannot_assess_count: int
    side_view_meets_count: int
    side_view_does_not_meet_count: int
    side_view_cannot_assess_count: int
    priority_actions: List[str] = Field(default_factory=list)
    coaching_mode: Literal["deterministic_local", "gemini_grounded"] = "deterministic_local"
    skill_version: str


class AnalysisResult(BaseModel):
    job_id: str
    created_at: str
    updated_at: str
    video_metadata: VideoMetadata
    quality: QualityReport
    reps: List[RepMetrics] = Field(default_factory=list)
    findings: List[Finding] = Field(default_factory=list)
    summary: AssessmentSummary
    frames: List[FrameData] = Field(default_factory=list)
    bar_seed: Optional[Dict[str, Any]] = None
    disclosures: List[str] = Field(default_factory=list)


class JobStatusResponse(BaseModel):
    job_id: str
    status: JobState
    progress_pct: int
    stage_message: str
    error: Optional[str] = None
    result: Optional[AnalysisResult] = None
