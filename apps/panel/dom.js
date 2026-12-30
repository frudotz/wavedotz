export const $ = (id) => document.getElementById(id);

export function el(tag, cls = "", text = null) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = String(text);
  return node;
}

export function btn(text, onClick, cls = "btn-secondary", attrs = {}) {
  const b = el("button", cls, text);
  b.type = attrs.type || "button";
  if (onClick) b.addEventListener("click", onClick);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "type" || v == null || v === false) continue;
    if (v === true) b.setAttribute(k, "");
    else b.setAttribute(k, String(v));
  }
  return b;
}

/**
 * Safe minimal markdown renderer (code fences, inline code, bold).
 * Writes exclusively with textContent and Text nodes.
 */
export function richText(root, text) {
  root.replaceChildren();
  if (!text) return;
  const parts = String(text).split(/```[^\n]*\n?/);
  parts.forEach((part, index) => {
    if (index % 2 === 1) {
      const pre = el("pre");
      pre.append(el("code", "", part.replace(/\n$/, "")));
      root.append(pre);
      return;
    }
    for (const para of part.split(/\n{2,}/)) {
      const trimmed = para.trim();
      if (!trimmed) continue;
      const p = el("p");
      for (const token of trimmed.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/)) {
        if (!token) continue;
        if (token.length > 2 && token.startsWith("`") && token.endsWith("`")) {
          p.append(el("code", "", token.slice(1, -1)));
        } else if (token.length > 4 && token.startsWith("**") && token.endsWith("**")) {
          p.append(el("strong", "", token.slice(2, -2)));
        } else {
          p.append(document.createTextNode(token));
        }
      }
      root.append(p);
    }
  });
}

export function formatTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  try {
    return d.toLocaleString("tr-TR", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

export function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const whole = Math.floor(seconds);
  const mins = Math.floor(whole / 60);
  const secs = whole % 60;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export function formatNumber(value, digits = 1) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return value.toFixed(digits);
}

export function formatBytes(bytes) {
  if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes < 0) return "0 B";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let idx = 0;
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024;
    idx += 1;
  }
  return `${value.toFixed(value >= 100 ? 0 : 1)} ${units[idx]}`;
}

export function formatValue(value) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Açık" : "Kapalı";
  if (typeof value === "number") {
    return Number.isInteger(value) ? String(value) : String(Number(value.toFixed(3)));
  }
  if (typeof value === "string") return value;
  if (Array.isArray(value)) {
    if (!value.length) return "Boş";
    if (value.length <= 4 && value.every((v) => typeof v !== "object" || v === null)) {
      return value.map(formatValue).join(", ");
    }
    return `${value.length} öğe`;
  }
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}
