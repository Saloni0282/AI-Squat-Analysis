import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  FileVideo,
  Info,
  RefreshCw,
  ShieldCheck,
  Upload,
} from "lucide-react";
import { fetchConfig, pollJob, reassessJob, retrackBar, uploadVideo } from "./api.js";
import VideoOverlayPlayer from "./components/VideoOverlayPlayer.jsx";
import FindingsPanel from "./components/FindingsPanel.jsx";
import SkillDrawer from "./components/SkillDrawer.jsx";

const STAGES = [
  ["validating", "Validate"],
  ["pose_tracking", "Pose tracking"],
  ["barbell_tracking", "Barbell path"],
  ["biomechanics", "Rep mechanics"],
  ["assessing", "Skill rules"],
];

export default function App() {
  const [config, setConfig] = useState(null);
  const [configError, setConfigError] = useState(null);
  const [phase, setPhase] = useState("upload"); // upload | processing | results
  const [uploadPct, setUploadPct] = useState(0);
  const [job, setJob] = useState(null);
  const [error, setError] = useState(null);
  const [dragActive, setDragActive] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [seekTarget, setSeekTarget] = useState(null);
  const [reassessing, setReassessing] = useState(false);
  const [retracking, setRetracking] = useState(false);
  const fileInputRef = useRef(null);
  const pollRef = useRef(null);

  useEffect(() => {
    fetchConfig()
      .then(setConfig)
      .catch((e) => setConfigError(e.message));
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, []);

  const startPolling = useCallback((jobId) => {
    if (pollRef.current) clearInterval(pollRef.current);
    pollRef.current = setInterval(async () => {
      try {
        const status = await pollJob(jobId);
        setJob(status);
        if (status.status === "completed") {
          clearInterval(pollRef.current);
          pollRef.current = null;
          setPhase("results");
        } else if (status.status === "failed") {
          clearInterval(pollRef.current);
          pollRef.current = null;
          setError(status.error || "Video processing failed.");
          setPhase("upload");
        }
      } catch (e) {
        clearInterval(pollRef.current);
        pollRef.current = null;
        setError(e.message);
        setPhase("upload");
      }
    }, 650);
  }, []);

  const handleFile = async (file) => {
    if (!file) return;
    setError(null);
    setUploadPct(0);
    setPhase("processing");
    setJob({ status: "queued", progress_pct: 0, stage_message: "Uploading video..." });
    try {
      const resp = await uploadVideo(file, (pct) => setUploadPct(pct));
      setJob({ status: "queued", progress_pct: 4, stage_message: "Starting analysis pipeline..." });
      startPolling(resp.job_id);
    } catch (e) {
      setError(e.message);
      setPhase("upload");
    }
  };

  const handleReassess = async () => {
    if (!job?.result?.job_id) return;
    setReassessing(true);
    setError(null);
    try {
      const updated = await reassessJob(job.result.job_id);
      setJob((prev) => ({ ...prev, result: updated }));
    } catch (e) {
      setError(e.message);
    } finally {
      setReassessing(false);
    }
  };

  const handleRetrackBar = async (seed) => {
    if (!job?.result?.job_id) return;
    setRetracking(true);
    setError(null);
    try {
      const updated = await retrackBar(job.result.job_id, seed);
      setJob((prev) => ({ ...prev, result: updated }));
    } catch (e) {
      setError(e.message);
    } finally {
      setRetracking(false);
    }
  };

  const reset = () => {
    if (pollRef.current) clearInterval(pollRef.current);
    setPhase("upload");
    setJob(null);
    setError(null);
    setUploadPct(0);
    setSeekTarget(null);
  };

  const result = job?.result;
  const stageIdx = STAGES.findIndex(([id]) => id === job?.status);

  return (
    <div className="app-shell">
      <header className="top-bar">
        <div className="brand" onClick={reset} role="button" tabIndex={0}>
          <span className="brand-mark">SC</span>
          <div>
            <div className="brand-name">SquatCheck</div>
            <div className="brand-sub">Document-grounded barbell squat review</div>
          </div>
        </div>
        <div className="top-actions">
          {config && (
            <span className="meta-pill">
              <ShieldCheck size={13} />
              Skill v{config.skill_version} · {config.rule_count} rules
            </span>
          )}
          <button className="btn secondary" onClick={() => setDrawerOpen(true)}>
            <BookOpen size={14} /> Skill Rules
          </button>
          {phase === "results" && (
            <button className="btn primary" onClick={reset}>
              <Upload size={14} /> New Video
            </button>
          )}
        </div>
      </header>

      <main className="main-content">
        {configError && (
          <div className="banner error">
            Backend API unreachable ({configError}). Start the FastAPI server on port 8000 and refresh.
          </div>
        )}
        {error && (
          <div className="banner error">
            <AlertTriangle size={15} />
            <span>{error}</span>
          </div>
        )}

        {/* UPLOAD VIEW */}
        {phase === "upload" && (
          <section className="upload-view">
            <div className="hero">
              <h1>Upload a side-view squat video. Get evidence you can verify.</h1>
              <p>
                Every assessment cites the supplied reference document (<strong>ref pp. 1–35</strong>),
                separates measured landmarks from estimates, and returns <strong>cannot assess</strong> instead
                of guessing when view angle or occlusion gets in the way.
              </p>
            </div>

            <div
              className={`dropzone ${dragActive ? "drag" : ""}`}
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragActive(false);
                handleFile(e.dataTransfer.files?.[0]);
              }}
              onClick={() => fileInputRef.current?.click()}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept=".mp4,.mov,.webm,.m4v,.avi,video/*"
                hidden
                onChange={(e) => handleFile(e.target.files?.[0])}
              />
              <div className="drop-icon">
                <FileVideo size={30} />
              </div>
              <div className="drop-title">Drop your squat video here, or click to browse</div>
              <div className="drop-meta">
                {config
                  ? `${config.supported_formats.join(", ").toUpperCase()} · Max ${config.max_video_seconds}s · Max ${config.max_upload_mb} MB · Multiple reps supported`
                  : "MP4, MOV, WebM, M4V, AVI · Max 90s · Max 100 MB"}
              </div>
              <span className="live-badge">Live analysis — runs fresh on your uploaded video</span>
            </div>

            <div className="tips-card">
              <h3>Recording tips for trustworthy results</h3>
              <ul>
                {(config?.recording_tips || [
                  "Film directly from the side (90° profile) around hip height.",
                  "Keep head, hips, knees, feet, and the barbell plate inside the frame.",
                  "Use a steady surface or tripod to avoid handheld shake.",
                  "Good contrast around the barbell plate improves automatic bar-path tracking.",
                ]).map((tip, i) => (
                  <li key={i}>
                    <CheckCircle2 size={14} />
                    <span>{tip}</span>
                  </li>
                ))}
              </ul>
            </div>
          </section>
        )}

        {/* PROCESSING VIEW */}
        {phase === "processing" && (
          <section className="processing-view">
            <div className="proc-card">
              <h2>Analyzing your squat video…</h2>
              <p className="proc-sub">
                {uploadPct < 100
                  ? `Uploading video (${uploadPct}%)`
                  : job?.stage_message || "Running pipeline…"}
              </p>

              <div className="progress-track">
                <div
                  className="progress-fill"
                  style={{ width: `${Math.max(4, uploadPct < 100 ? uploadPct : job?.progress_pct || 4)}%` }}
                />
              </div>

              <div className="stage-list">
                {STAGES.map(([id, label], i) => {
                  const done = stageIdx > i;
                  const active = stageIdx === i;
                  return (
                    <div key={id} className={`stage-item ${done ? "done" : active ? "active" : ""}`}>
                      <span className="stage-dot" />
                      <span>{label}</span>
                    </div>
                  );
                })}
              </div>
            </div>
          </section>
        )}

        {/* RESULTS VIEW */}
        {phase === "results" && result && (
          <section className="results-view">
            {/* Overall summary card */}
            <div className="summary-card">
              <div className="summary-main">
                <div className="summary-badges">
                  <span className={`quality-pill q-${result.quality.overall_rating}`}>
                    Video quality: {result.quality.overall_rating}
                  </span>
                  <span className="meta-pill">
                    Side-view score:{" "}
                    {result.quality.pose_good_frame_ratio < 0.3
                      ? "N/A (no person)"
                      : `${Math.round(result.quality.side_view_score * 100)}%`}
                  </span>
                  <span className="meta-pill">
                    Bar tracking: {result.quality.barbell_tracking_status.replace("_", " ")} (
                    {Math.round(result.quality.barbell_coverage_ratio * 100)}%)
                  </span>
                  <span className="meta-pill">
                    Coaching:{" "}
                    {result.summary.coaching_mode === "gemini_grounded"
                      ? "Gemini (grounded)"
                      : "Deterministic local"}
                  </span>
                </div>
                <h1>{result.summary.overall_headline}</h1>
                <p>{result.summary.overall_narrative}</p>

                {result.quality.warnings.length > 0 && (
                  <div className="warnings-box">
                    {result.quality.warnings.map((w, i) => (
                      <div key={i} className="warn-line">
                        <AlertTriangle size={14} />
                        <span>{w}</span>
                      </div>
                    ))}
                  </div>
                )}

                {result.summary.priority_actions.length > 0 && (
                  <div className="actions-box">
                    <strong>Priority actions (grounded in ref pp. 1–35)</strong>
                    <ul>
                      {result.summary.priority_actions.map((a, i) => (
                        <li key={i}>{a}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>

              <div className="summary-stats">
                <div className="stat-box">
                  <span className="stat-num">{result.summary.reps_detected}</span>
                  <span className="stat-lbl">Reps</span>
                </div>
                <div className="stat-box meet">
                  <span className="stat-num">{result.summary.meets_count}</span>
                  <span className="stat-lbl">Meets</span>
                </div>
                <div className="stat-box dnm">
                  <span className="stat-num">{result.summary.does_not_meet_count}</span>
                  <span className="stat-lbl">Needs work</span>
                </div>
                <div className="stat-box ca">
                  <span className="stat-num">{result.summary.cannot_assess_count}</span>
                  <span className="stat-lbl">Cannot assess</span>
                </div>
                <button
                  className="btn secondary full-w"
                  disabled={reassessing}
                  onClick={handleReassess}
                  title="Reload skills/squat_rules.yaml and re-evaluate without re-tracking video"
                >
                  <RefreshCw size={13} />
                  {reassessing ? "Re-assessing…" : "Re-assess w/ Skill"}
                </button>
              </div>
            </div>

            {/* Two-column workspace */}
            <div className="workspace-grid">
              <div className="video-col">
                <VideoOverlayPlayer
                  result={result}
                  seekTarget={seekTarget}
                  onRetrackBar={handleRetrackBar}
                  retracking={retracking}
                />
              </div>
              <div className="findings-col">
                <FindingsPanel
                  result={result}
                  onJump={(timeSec, frameIndex) =>
                    setSeekTarget({ timeSec, frameIndex, nonce: Date.now() })
                  }
                />
              </div>
            </div>

            {/* Disclosures strip */}
            <div className="disclosures-card">
              <div className="disc-title">
                <Info size={14} /> Methodology & transparency disclosures
              </div>
              <ul>
                {result.disclosures.map((d, i) => (
                  <li key={i}>{d}</li>
                ))}
              </ul>
            </div>
          </section>
        )}
      </main>

      <SkillDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        hasJob={Boolean(result)}
        onReassessAfterSave={handleReassess}
      />
    </div>
  );
}
