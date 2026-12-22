import React, { useMemo, useState } from "react";
import { AlertTriangle, BookOpen, CheckCircle2, HelpCircle, PlayCircle, XCircle } from "lucide-react";

const STATUS_META = {
  meets_standard: {
    label: "Meets standard",
    cls: "status-meet",
    Icon: CheckCircle2,
  },
  does_not_meet_standard: {
    label: "Does not meet standard",
    cls: "status-dnm",
    Icon: XCircle,
  },
  cannot_assess: {
    label: "Cannot assess",
    cls: "status-ca",
    Icon: HelpCircle,
  },
};

export default function FindingsPanel({ result, onJump }) {
  const [filter, setFilter] = useState("all");

  const filtered = useMemo(() => {
    const items = result.findings || [];
    if (filter === "all") return items;
    if (filter === "side_view") {
      return items.filter((f) => f.scope === "rep");
    }
    if (filter === "dnm") {
      return items.filter((f) => f.result === "does_not_meet_standard");
    }
    if (filter === "cannot_assess") {
      return items.filter((f) => f.result === "cannot_assess");
    }
    if (filter.startsWith("rep_")) {
      const repNum = parseInt(filter.replace("rep_", ""), 10);
      return items.filter((f) => f.rep_index === repNum || f.scope === "set");
    }
    return items;
  }, [result.findings, filter]);

  return (
    <div className="findings-panel">
      <div className="findings-header">
        <h2>Structured findings</h2>
        <span className="muted-count">{filtered.length} shown</span>
      </div>

      <div className="filter-tabs">
        <button className={filter === "all" ? "tab active" : "tab"} onClick={() => setFilter("all")}>
          All ({result.findings.length})
        </button>
        <button className={filter === "dnm" ? "tab active" : "tab"} onClick={() => setFilter("dnm")}>
          Needs attention ({result.summary.does_not_meet_count})
        </button>
        <button
          className={filter === "cannot_assess" ? "tab active" : "tab"}
          onClick={() => setFilter("cannot_assess")}
        >
          Cannot assess ({result.summary.cannot_assess_count})
        </button>
        {result.reps.map((r) => (
          <button
            key={r.rep_index}
            className={filter === `rep_${r.rep_index}` ? "tab active" : "tab"}
            onClick={() => setFilter(`rep_${r.rep_index}`)}
          >
            Rep {r.rep_index}
          </button>
        ))}
      </div>

      <div className="findings-list">
        {filtered.map((f) => {
          const meta = STATUS_META[f.result] || STATUS_META.cannot_assess;
          const Icon = meta.Icon;
          const refText = f.source_reference_pages?.length
            ? `ref p. ${f.source_reference_pages.join(", ")}`
            : "ref doc";
          const pdfTitle = f.source_pdf_pages?.length
            ? `Combined PDF p. ${f.source_pdf_pages.join(", ")}`
            : "";

          return (
            <article key={f.id} className={`finding-card ${meta.cls}`}>
              <div className="finding-top">
                <div className="finding-title-group">
                  <span className={`result-badge ${meta.cls}`}>
                    <Icon size={14} />
                    {meta.label}
                  </span>
                  <span className="scope-pill">
                    {f.scope === "rep" ? `Rep ${f.rep_index}` : "Set / View limit"}
                  </span>
                  <span className="citation-pill" title={`${pdfTitle} · ${f.source_sections.join(" | ")}`}>
                    <BookOpen size={12} />
                    {refText}
                  </span>
                  {f.tolerance_source === "prototype_heuristic" && (
                    <span
                      className="heuristic-pill"
                      title="Qualitative document standard evaluated using a transparent prototype engineering tolerance (not claimed as a PDF cutoff)."
                    >
                      Heuristic tol.
                    </span>
                  )}
                </div>
                {f.timestamp_sec !== null && (
                  <button
                    className="jump-btn"
                    onClick={() => onJump(f.timestamp_sec, f.frame_index)}
                    title={`Jump to frame ${f.frame_index}`}
                  >
                    <PlayCircle size={13} />
                    {f.timestamp_sec.toFixed(2)}s (f{f.frame_index})
                  </button>
                )}
              </div>

              <h3>{f.rule_name}</h3>

              <div className="measurement-row">
                <span className="m-label">Observation:</span>
                <span className="m-value mono">{f.measurement_text}</span>
                <span className={`conf-pill conf-${f.confidence_label}`}>
                  {f.confidence_label === "unavailable" ? "no visual evidence" : `${f.confidence_label} conf.`}
                </span>
              </div>

              <p className="finding-body">{f.explanation}</p>

              <div className="feedback-box">
                <strong>Next action:</strong> {f.actionable_feedback}
              </div>

              {f.uncertainty_note && (
                <div className="uncertainty-row">
                  <AlertTriangle size={12} />
                  <span>{f.uncertainty_note}</span>
                </div>
              )}
            </article>
          );
        })}
      </div>
    </div>
  );
}
