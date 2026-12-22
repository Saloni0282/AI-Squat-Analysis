import React, { useEffect, useState } from "react";
import { RefreshCw, Save, X } from "lucide-react";
import { fetchSkill, saveSkillYaml } from "../api.js";

const VIEW_LABELS = {
  side_view: { text: "Side-view", cls: "v-side" },
  partial_side_view: { text: "Partial", cls: "v-partial" },
  not_side_view: { text: "Not side-view", cls: "v-no" },
};

export default function SkillDrawer({ open, onClose, hasJob, onReassessAfterSave }) {
  const [tab, setTab] = useState("rules");
  const [yamlText, setYamlText] = useState("");
  const [rules, setRules] = useState([]);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState(null);
  const [err, setErr] = useState(null);

  useEffect(() => {
    if (!open) return;
    setMsg(null);
    setErr(null);
    fetchSkill()
      .then((data) => {
        setYamlText(data.yaml);
        setRules(data.parsed?.rules || []);
      })
      .catch((e) => setErr(e.message));
  }, [open]);

  if (!open) return null;

  const handleSave = async (reassess) => {
    setSaving(true);
    setErr(null);
    setMsg(null);
    try {
      const saved = await saveSkillYaml(yamlText);
      setRules(saved.parsed?.rules || []);
      if (reassess && hasJob) {
        await onReassessAfterSave();
        setMsg("Skill saved & current video re-assessed live!");
      } else {
        setMsg("Skill saved to skills/squat_rules.yaml.");
      }
    } catch (e) {
      setErr(e.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-header">
          <div>
            <h2>Agent Skill Rules</h2>
            <p className="drawer-sub">
              Stored separately in <code>skills/squat_rules.yaml</code> — edit any rule without rewriting app code.
            </p>
          </div>
          <button className="icon-btn" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <div className="drawer-tabs">
          <button className={tab === "rules" ? "tab active" : "tab"} onClick={() => setTab("rules")}>
            Viewability Matrix ({rules.length})
          </button>
          <button className={tab === "yaml" ? "tab active" : "tab"} onClick={() => setTab("yaml")}>
            Edit YAML live
          </button>
        </div>

        {err && <div className="banner error">{err}</div>}
        {msg && <div className="banner ok">{msg}</div>}

        {tab === "rules" ? (
          <div className="drawer-scroll">
            {rules.map((r) => {
              const vl = VIEW_LABELS[r.view_assessability] || VIEW_LABELS.partial_side_view;
              return (
                <div key={r.id} className="skill-rule-row">
                  <div className="skill-rule-top">
                    <strong>{r.name}</strong>
                    <span className={`view-pill ${vl.cls}`}>{vl.text}</span>
                    <span className="citation-pill">
                      ref p. {(r.source?.reference_pages || []).join(", ")}
                    </span>
                    {r.enabled === false && <span className="disabled-pill">disabled</span>}
                  </div>
                  <p className="skill-doc">{r.document_standard}</p>
                  <p className="skill-note">{r.side_view_note}</p>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="drawer-editor-wrap">
            <textarea
              className="yaml-editor mono"
              value={yamlText}
              onChange={(e) => setYamlText(e.target.value)}
              spellCheck={false}
            />
            <div className="drawer-actions">
              <button className="btn secondary" disabled={saving} onClick={() => handleSave(false)}>
                <Save size={14} /> Save YAML
              </button>
              {hasJob && (
                <button className="btn primary" disabled={saving} onClick={() => handleSave(true)}>
                  <RefreshCw size={14} /> Save & Re-assess Video
                </button>
              )}
            </div>
          </div>
        )}
      </aside>
    </div>
  );
}
