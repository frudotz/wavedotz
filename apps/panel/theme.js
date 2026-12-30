import { anyConsent, answered, consentFields } from "./consent.js";
import { btn, el } from "./dom.js";

export const THEMES = [
  ["mor", "Mor"],
  ["mavi", "Mavi"],
  ["kirmizi", "Kırmızı"],
  ["yesil", "Yeşil"],
  ["sari", "Sarı"],
  ["kontrast", "Koyu kontrast"],
];
const KEY = "auralith.theme";

export function applyTheme(theme) {
  const known = THEMES.some(([id]) => id === theme) ? theme : "mor";
  document.documentElement.dataset.theme = known;
  try {
    localStorage.setItem(KEY, known);
  } catch {
    // Storage blocked: the theme still comes from the config
  }
}

// Before the config arrives, so the panel does not flash in another colour
export function restoreTheme() {
  try {
    applyTheme(localStorage.getItem(KEY));
  } catch {
    applyTheme("mor");
  }
}

export function assistantTitle(name) {
  const clean = String(name || "").trim();
  if (!clean) return "Auralith";
  const lower = clean.toLocaleLowerCase("tr");
  const vowels = lower.match(/[aeıioöuüâîû]/g);
  const last = vowels ? vowels[vowels.length - 1] : "i";
  const suffix = "aıâ".includes(last) ? "ın" : "ouû".includes(last) ? "un" : "öü".includes(last) ? "ün" : "in";
  const joint = /[aeıioöuüâîû]$/.test(lower) ? "n" : "";
  return `${clean}'${joint}${suffix} asistanı`;
}

export function themePicker(current, onPick, disabled = false) {
  const set = el("fieldset", "theme-picker");
  set.append(el("legend", "field-label", "Tema"));
  for (const [id, label] of THEMES) {
    const wrap = el("label", "theme-option");
    const input = el("input", "sr-only");
    input.type = "radio";
    input.name = "theme";
    input.value = id;
    input.checked = id === current;
    input.disabled = disabled;
    input.addEventListener("change", () => onPick(id));
    const swatch = el("span", "theme-swatch");
    swatch.dataset.theme = id;
    wrap.append(input, swatch, el("span", "small", label));
    set.append(wrap);
  }
  return set;
}

export function renderWelcome(section, { config, onSave, onSkip }) {
  let theme = config.ui?.theme || "mor";
  const privacy = { ...config.privacy };
  const form = el("form", "welcome-card");
  const title = el("h2", "gradient-text", "Hoş geldin");
  title.id = "welcomeTitle";
  const field = el("label", "field-col");
  const input = el("input", "field-input");
  input.required = true;
  input.maxLength = 60;
  input.value = config.ui?.producer_name || "";
  input.autocomplete = "nickname";
  field.append(el("span", "field-label", "Prodüktör adın ne?"), input);
  const error = el("p", "warn-text small");
  error.setAttribute("role", "alert");
  const save = btn("Başla", null, "btn-primary", { type: "submit" });
  const row = el("div", "row");
  row.append(btn("Sonra", onSkip, "btn-secondary"), save);
  form.append(
    title,
    field,
    themePicker(theme, (id) => {
      theme = id;
      applyTheme(id);
    }),
    consentFields(privacy),
    el("p", "dim small", "Adın ve zevkin bilgisayarındaki Obsidian notlarında tutulur; asistan bunları yalnız izin verdiğin yapay zekâya gösterir."),
    error,
    row,
  );
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const name = input.value.trim();
    if (!name) return;
    if (!anyConsent(privacy)) {
      error.textContent = "Çalışabilmem için en az bir yapay zekâya izin ver.";
      return;
    }
    save.disabled = true;
    try {
      await onSave({ producer_name: name, theme }, answered(privacy));
    } catch (err) {
      error.textContent = err.message || "Kaydedilemedi.";
      save.disabled = false;
    }
  });
  section.replaceChildren(form);
  if (!section.open) section.showModal();
  (input.value ? form.querySelector("input[type=checkbox]") : input).focus();
}
