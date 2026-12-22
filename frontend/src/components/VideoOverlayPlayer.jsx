import React, { useEffect, useMemo, useRef, useState } from "react";
import { Crosshair, Pause, Play, RotateCcw, SkipBack } from "lucide-react";
import { apiUrl } from "../api.js";

const BONE_LINKS = [
  ["ear", "shoulder"],
  ["shoulder", "hip"],
  ["hip", "knee"],
  ["knee", "ankle"],
  ["ankle", "heel"],
  ["heel", "toe"],
  ["ankle", "toe"],
  ["shoulder", "elbow"],
  ["elbow", "wrist"],
];

function computeContainRect(containerW, containerH, mediaW, mediaH) {
  if (!mediaW || !mediaH || !containerW || !containerH) {
    return { x: 0, y: 0, w: containerW, h: containerH };
  }
  const mediaAspect = mediaW / mediaH;
  const boxAspect = containerW / containerH;
  if (mediaAspect > boxAspect) {
    const w = containerW;
    const h = containerW / mediaAspect;
    return { x: 0, y: (containerH - h) / 2, w, h };
  }
  const h = containerH;
  const w = containerH * mediaAspect;
  return { x: (containerW - w) / 2, y: 0, w, h };
}

function findNearestFrame(frames, timeSec) {
  if (!frames || frames.length === 0) return null;
  let lo = 0;
  let hi = frames.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (frames[mid].timestamp_sec < timeSec) lo = mid + 1;
    else hi = mid;
  }
  if (lo > 0) {
    const dPrev = Math.abs(frames[lo - 1].timestamp_sec - timeSec);
    const dCurr = Math.abs(frames[lo].timestamp_sec - timeSec);
    if (dPrev <= dCurr) return frames[lo - 1];
  }
  return frames[lo];
}

export default function VideoOverlayPlayer({
  result,
  seekTarget,
  onRetrackBar,
  retracking,
}) {
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const stageRef = useRef(null);

  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [speed, setSpeed] = useState(0.5);
  const [seedMode, setSeedMode] = useState(false);
  const [resizeTick, setResizeTick] = useState(0);
  const [layers, setLayers] = useState({
    skeleton: true,
    barPath: true,
    midfoot: true,
    angles: true,
    currentRepTrailOnly: false,
  });

  const videoSrc = useMemo(() => apiUrl(`/api/jobs/${result.job_id}/video`), [result.job_id]);
  const currentFrame = useMemo(
    () => findNearestFrame(result.frames, currentTime),
    [result.frames, currentTime]
  );

  // External seek requests (from clicking a finding card or rep button)
  useEffect(() => {
    if (!seekTarget || !videoRef.current) return;
    const vid = videoRef.current;
    vid.pause();
    vid.currentTime = Math.max(0, Math.min(seekTarget.timeSec, result.video_metadata.duration_sec));
    setCurrentTime(vid.currentTime);
    setPlaying(false);
  }, [seekTarget, result.video_metadata.duration_sec]);

  useEffect(() => {
    if (videoRef.current) {
      videoRef.current.playbackRate = speed;
    }
  }, [speed]);

  // Smooth sync loop while playing
  useEffect(() => {
    let rafId = null;
    const tick = () => {
      const vid = videoRef.current;
      if (vid) {
        setCurrentTime(vid.currentTime);
      }
      if (playing) {
        rafId = requestAnimationFrame(tick);
      }
    };
    if (playing) {
      rafId = requestAnimationFrame(tick);
    }
    return () => {
      if (rafId) cancelAnimationFrame(rafId);
    };
  }, [playing]);

  useEffect(() => {
    const stage = stageRef.current;
    if (!stage || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setResizeTick((t) => t + 1));
    ro.observe(stage);
    return () => ro.disconnect();
  }, []);

  // Draw synchronized HiDPI canvas overlay
  useEffect(() => {
    const canvas = canvasRef.current;
    const stage = stageRef.current;
    if (!canvas || !stage) return;

    const box = stage.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.round(box.width * dpr));
    canvas.height = Math.max(1, Math.round(box.height * dpr));
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, box.width, box.height);

    const rect = computeContainRect(
      box.width,
      box.height,
      result.video_metadata.width,
      result.video_metadata.height
    );

    const toPx = (pt) => ({
      x: rect.x + pt.x * rect.w,
      y: rect.y + pt.y * rect.h,
    });

    if (!currentFrame) return;

    // 1) Midfoot vertical plumb line (ref pp. 8–11)
    if (layers.midfoot && currentFrame.midfoot_x !== null) {
      const mx = rect.x + currentFrame.midfoot_x * rect.w;
      ctx.save();
      ctx.strokeStyle =
        currentFrame.midfoot_source === "measured"
          ? "rgba(16, 185, 129, 0.85)"
          : "rgba(245, 158, 11, 0.85)";
      ctx.lineWidth = 2;
      ctx.setLineDash([6, 5]);
      ctx.beginPath();
      ctx.moveTo(mx, rect.y + rect.h * 0.06);
      ctx.lineTo(mx, rect.y + rect.h * 0.96);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = "rgba(15, 23, 42, 0.78)";
      ctx.fillRect(mx - 34, rect.y + rect.h * 0.92 - 14, 68, 18);
      ctx.fillStyle =
        currentFrame.midfoot_source === "measured" ? "#6ee7b7" : "#fcd34d";
      ctx.font = "600 10px Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(
        currentFrame.midfoot_source === "measured" ? "MIDFOOT" : "MIDFOOT (est)",
        mx,
        rect.y + rect.h * 0.92 - 2
      );
      ctx.restore();
    }

    // 2) Barbell path trail (splits cleanly at missing gaps — never fakes lines!)
    if (layers.barPath) {
      const activeRep = currentFrame.rep_index;
      const trailFrames = result.frames.filter((f) => {
        if (f.timestamp_sec > currentFrame.timestamp_sec + 0.001) return false;
        if (layers.currentRepTrailOnly && activeRep !== null) {
          return f.rep_index === activeRep;
        }
        return true;
      });

      let prev = null;
      for (const f of trailFrames) {
        const bp = f.barbell;
        if (!bp || bp.source === "missing" || bp.x === null || bp.y === null) {
          prev = null;
          continue;
        }
        const currPx = toPx(bp);
        if (prev) {
          ctx.save();
          const isEst = bp.source === "estimated" || prev.source === "estimated";
          ctx.strokeStyle =
            f.phase === "ascent"
              ? "rgba(249, 115, 22, 0.92)"
              : f.phase === "bottom"
              ? "rgba(250, 204, 21, 0.95)"
              : "rgba(14, 165, 233, 0.92)";
          ctx.lineWidth = isEst ? 2.2 : 3.2;
          if (isEst) ctx.setLineDash([4, 4]);
          ctx.beginPath();
          ctx.moveTo(prev.px.x, prev.px.y);
          ctx.lineTo(currPx.x, currPx.y);
          ctx.stroke();
          ctx.restore();
        }
        prev = { px: currPx, source: bp.source };
      }

      // Draw current bar marker
      const cb = currentFrame.barbell;
      if (cb && cb.source !== "missing" && cb.x !== null && cb.y !== null) {
        const p = toPx(cb);
        const lowBarTrust =
          result.quality.barbell_tracking_status === "low_confidence" ||
          cb.source !== "measured";
        ctx.save();
        ctx.beginPath();
        ctx.arc(p.x, p.y, 8, 0, Math.PI * 2);
        if (!lowBarTrust) {
          ctx.fillStyle = "rgba(14, 165, 233, 0.25)";
          ctx.fill();
          ctx.strokeStyle = "#38bdf8";
          ctx.lineWidth = 2.5;
        } else {
          ctx.strokeStyle = "#fbbf24";
          ctx.lineWidth = 2.2;
          ctx.setLineDash([3, 3]);
        }
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.beginPath();
        ctx.arc(p.x, p.y, 3, 0, Math.PI * 2);
        ctx.fillStyle = !lowBarTrust ? "#38bdf8" : "#fbbf24";
        ctx.fill();
        ctx.restore();
      }
    }

    // 3) Pose skeleton & measured vs estimated landmarks
    if (layers.skeleton) {
      const lms = currentFrame.landmarks || {};
      // Highlight hip-to-knee depth line explicitly
      const hip = lms.hip;
      const knee = lms.knee;
      if (
        hip &&
        knee &&
        hip.source !== "missing" &&
        knee.source !== "missing" &&
        hip.x !== null &&
        knee.x !== null
      ) {
        const hp = toPx(hip);
        const kp = toPx(knee);
        const belowParallel = hip.y > knee.y;
        ctx.save();
        ctx.strokeStyle = belowParallel ? "rgba(34, 197, 94, 0.9)" : "rgba(244, 63, 94, 0.85)";
        ctx.lineWidth = 1.5;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(kp.x - 24, kp.y);
        ctx.lineTo(hp.x + 24, kp.y);
        ctx.stroke();
        ctx.restore();
      }

      for (const [aName, bName] of BONE_LINKS) {
        const a = lms[aName];
        const b = lms[bName];
        if (!a || !b || a.source === "missing" || b.source === "missing") continue;
        if (a.x === null || b.x === null) continue;
        const pa = toPx(a);
        const pb = toPx(b);
        const isEst = a.source === "estimated" || b.source === "estimated";
        ctx.save();
        ctx.strokeStyle = isEst ? "rgba(251, 191, 36, 0.88)" : "rgba(248, 250, 252, 0.92)";
        ctx.lineWidth = isEst ? 2.2 : 2.8;
        if (isEst) ctx.setLineDash([5, 4]);
        ctx.beginPath();
        ctx.moveTo(pa.x, pa.y);
        ctx.lineTo(pb.x, pb.y);
        ctx.stroke();
        ctx.restore();
      }

      // Draw landmarks
      Object.entries(lms).forEach(([name, pt]) => {
        if (!pt || pt.source === "missing" || pt.x === null || pt.y === null) return;
        const p = toPx(pt);
        const isCore = ["hip", "knee", "ankle", "shoulder"].includes(name);
        const r = isCore ? 5.5 : 4;
        ctx.save();
        ctx.beginPath();
        ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
        if (pt.source === "measured") {
          ctx.fillStyle = name === "hip" ? "#22c55e" : name === "knee" ? "#38bdf8" : "#f8fafc";
          ctx.fill();
          ctx.strokeStyle = "#0f172a";
          ctx.lineWidth = 1.5;
          ctx.stroke();
        } else {
          // Hollow dashed amber circle for estimated / low-confidence landmarks
          ctx.fillStyle = "rgba(15, 23, 42, 0.65)";
          ctx.fill();
          ctx.strokeStyle = "#fbbf24";
          ctx.lineWidth = 2;
          ctx.setLineDash([2, 2]);
          ctx.stroke();
        }
        ctx.restore();
      });
    }

    // 4) On-canvas angle labels
    if (layers.angles) {
      const lms = currentFrame.landmarks || {};
      const drawBadge = (pt, text, color = "#f8fafc") => {
        if (!pt || pt.source === "missing" || pt.x === null) return;
        const p = toPx(pt);
        ctx.save();
        ctx.font = "600 11px JetBrains Mono, monospace";
        const tw = ctx.measureText(text).width;
        ctx.fillStyle = "rgba(15, 23, 42, 0.8)";
        ctx.fillRect(p.x + 10, p.y - 10, tw + 10, 18);
        ctx.fillStyle = color;
        ctx.fillText(text, p.x + 15, p.y + 3);
        ctx.restore();
      };
      if (currentFrame.back_angle_deg !== null) {
        drawBadge(lms.shoulder, `Back ${currentFrame.back_angle_deg}°`, "#a7f3d0");
      }
      if (currentFrame.knee_angle_deg !== null) {
        drawBadge(lms.knee, `Knee ${currentFrame.knee_angle_deg}°`, "#bae6fd");
      }
    }

    // Seed mode crosshair banner
    if (seedMode) {
      ctx.save();
      ctx.fillStyle = "rgba(14, 165, 233, 0.16)";
      ctx.fillRect(rect.x, rect.y, rect.w, rect.h);
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 2;
      ctx.setLineDash([6, 4]);
      ctx.strokeRect(rect.x + 2, rect.y + 2, rect.w - 4, rect.h - 4);
      ctx.restore();
    }
  }, [currentFrame, layers, result, seedMode, resizeTick]);

  const handleStageClick = async (e) => {
    if (!seedMode || !stageRef.current || !currentFrame || retracking) return;
    const box = stageRef.current.getBoundingClientRect();
    const rect = computeContainRect(
      box.width,
      box.height,
      result.video_metadata.width,
      result.video_metadata.height
    );
    const nx = (e.clientX - box.left - rect.x) / rect.w;
    const ny = (e.clientY - box.top - rect.y) / rect.h;
    if (nx < 0 || nx > 1 || ny < 0 || ny > 1) return;
    setSeedMode(false);
    await onRetrackBar({ x: nx, y: ny, frame_index: currentFrame.frame_index });
  };

  const togglePlay = () => {
    const vid = videoRef.current;
    if (!vid) return;
    if (vid.paused) {
      vid.play();
      setPlaying(true);
    } else {
      vid.pause();
      setPlaying(false);
    }
  };

  const jumpTo = (t) => {
    const vid = videoRef.current;
    if (!vid) return;
    vid.pause();
    vid.currentTime = Math.max(0, Math.min(t, result.video_metadata.duration_sec));
    setCurrentTime(vid.currentTime);
    setPlaying(false);
  };

  const toggleLayer = (key) => setLayers((prev) => ({ ...prev, [key]: !prev[key] }));

  return (
    <div className="player-card">
      <div
        ref={stageRef}
        className={`video-stage ${seedMode ? "seed-active" : ""}`}
        onClick={handleStageClick}
      >
        <video
          ref={videoRef}
          src={videoSrc}
          className="video-el"
          playsInline
          preload="auto"
          onTimeUpdate={(e) => setCurrentTime(e.target.currentTime)}
          onEnded={() => setPlaying(false)}
          onPause={() => setPlaying(false)}
          onPlay={() => setPlaying(true)}
        />
        <canvas ref={canvasRef} className="overlay-canvas" />
        {seedMode && (
          <div className="seed-banner">
            Click directly on the center of the barbell end / plate on this frame
          </div>
        )}
        {retracking && (
          <div className="retrack-overlay">Re-tracking barbell path…</div>
        )}
      </div>

      {/* Transport controls */}
      <div className="transport-bar">
        <button className="icon-btn" onClick={() => jumpTo(0)} title="Restart">
          <SkipBack size={16} />
        </button>
        <button className="icon-btn primary" onClick={togglePlay} title={playing ? "Pause" : "Play"}>
          {playing ? <Pause size={16} /> : <Play size={16} />}
        </button>
        <input
          type="range"
          className="scrubber"
          min={0}
          max={result.video_metadata.duration_sec || 1}
          step={0.01}
          value={currentTime}
          onChange={(e) => jumpTo(parseFloat(e.target.value))}
        />
        <span className="timecode mono">
          {currentTime.toFixed(2)}s / {result.video_metadata.duration_sec.toFixed(1)}s
        </span>
        <select
          className="speed-select"
          value={speed}
          onChange={(e) => setSpeed(parseFloat(e.target.value))}
          aria-label="Playback speed"
        >
          <option value={0.25}>0.25×</option>
          <option value={0.5}>0.5×</option>
          <option value={1}>1×</option>
        </select>
      </div>

      {/* Live frame readout */}
      <div className="hud-strip mono">
        <span>Frame {currentFrame?.frame_index ?? "—"}</span>
        <span>Phase: <strong>{currentFrame?.phase ?? "—"}</strong></span>
        <span>Rep: <strong>{currentFrame?.rep_index ?? "—"}</strong></span>
        <span>Back: <strong>{currentFrame?.back_angle_deg != null ? `${currentFrame.back_angle_deg}°` : "—"}</strong></span>
        <span>Knee: <strong>{currentFrame?.knee_angle_deg != null ? `${currentFrame.knee_angle_deg}°` : "—"}</strong></span>
        <span>Bar: <strong>{currentFrame?.barbell?.source ?? "missing"}</strong></span>
      </div>

      {/* Rep bottom jump chips */}
      {result.reps.length > 0 && (
        <div className="rep-jumps">
          <span className="muted-label">Jump to bottom:</span>
          {result.reps.map((r) => (
            <button
              key={r.rep_index}
              className="chip-btn"
              onClick={() => jumpTo(r.bottom_time_sec)}
            >
              Rep {r.rep_index} ({r.bottom_time_sec.toFixed(2)}s)
            </button>
          ))}
        </div>
      )}

      {/* Overlay toggles + bar re-seed */}
      <div className="layer-bar">
        <div className="layer-toggles">
          {[
            ["skeleton", "Skeleton"],
            ["barPath", "Bar path"],
            ["midfoot", "Midfoot line"],
            ["angles", "Angles"],
            ["currentRepTrailOnly", "Active rep trail"],
          ].map(([k, label]) => (
            <label key={k} className="toggle-pill">
              <input
                type="checkbox"
                checked={layers[k]}
                onChange={() => toggleLayer(k)}
              />
              <span>{label}</span>
            </label>
          ))}
        </div>
        <button
          className={`reseed-btn ${seedMode ? "active" : ""}`}
          disabled={retracking}
          onClick={() => {
            if (videoRef.current) {
              videoRef.current.pause();
              setPlaying(false);
            }
            setSeedMode((s) => !s);
          }}
        >
          {seedMode ? <RotateCcw size={14} /> : <Crosshair size={14} />}
          {seedMode ? "Cancel bar seed" : "Click bar end to re-seed"}
        </button>
      </div>

      {/* Measured vs Estimated Legend */}
      <div className="legend-row">
        <span className="legend-item">
          <span className="dot solid-meas" /> Measured point
        </span>
        <span className="legend-item">
          <span className="dot dashed-est" /> Estimated / interpolated
        </span>
        <span className="legend-item">
          <span className="line-swatch descent" /> Descent bar path
        </span>
        <span className="legend-item">
          <span className="line-swatch ascent" /> Ascent bar path
        </span>
        <span className="legend-item">
          <span className="line-swatch midfoot" /> Midfoot plumb line
        </span>
      </div>
    </div>
  );
}
