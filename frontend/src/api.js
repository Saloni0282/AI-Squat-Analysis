const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

export function apiUrl(path) {
  return `${API_BASE}${path}`;
}

export async function fetchConfig() {
  const res = await fetch(apiUrl("/api/config"));
  if (!res.ok) throw new Error("Could not connect to analysis server.");
  return res.json();
}

export async function fetchSkill() {
  const res = await fetch(apiUrl("/api/skill"));
  if (!res.ok) throw new Error("Failed to load skill rules.");
  return res.json();
}

export async function saveSkillYaml(yamlText) {
  const res = await fetch(apiUrl("/api/skill"), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ yaml: yamlText }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Failed to save skill YAML.");
  return data;
}

export function uploadVideo(file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", apiUrl("/api/analyze"));
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) {
        onProgress(Math.round((e.loaded / e.total) * 100));
      }
    };
    xhr.onload = () => {
      let data = {};
      try {
        data = JSON.parse(xhr.responseText || "{}");
      } catch {
        // ignore parse error
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(data);
      } else {
        reject(new Error(data.detail || `Upload failed (${xhr.status})`));
      }
    };
    xhr.onerror = () => reject(new Error("Network error while uploading video. Is the backend running?"));
    const fd = new FormData();
    fd.append("file", file);
    xhr.send(fd);
  });
}

export async function pollJob(jobId) {
  const res = await fetch(apiUrl(`/api/jobs/${jobId}`));
  if (!res.ok) throw new Error("Failed to fetch analysis status.");
  return res.json();
}

export async function reassessJob(jobId) {
  const res = await fetch(apiUrl(`/api/jobs/${jobId}/reassess`), { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Re-assessment failed.");
  return data;
}

export async function retrackBar(jobId, { x, y, frame_index }) {
  const res = await fetch(apiUrl(`/api/jobs/${jobId}/retrack-bar`), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ x, y, frame_index }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Barbell re-tracking failed.");
  return data;
}
