// Data permissions, asked at setup and shown again in the settings.
import { el } from "./dom.js";

const PROVIDERS = [
  ["agy", "Antigravity (Google)", "Sesleri dinler, müzik kararlarını verir."],
  ["codex", "Codex (OpenAI)", "Miksaj ve ikinci değerlendirme."],
  ["claude", "Claude Code (Anthropic)", "Ritim ve şarkı dizilişi."],
];

export const consentAsked = (config) => Object.keys(config?.privacy?.consents || {}).length > 0;
export const anyConsent = (privacy) => Object.values(privacy.consents || {}).some(Boolean);

function option(label, hint, checked, disabled, onChange) {
  const row = el("label", "checkbox-row");
  const input = el("input");
  input.type = "checkbox";
  input.checked = checked;
  input.disabled = disabled;
  input.addEventListener("change", () => onChange(input.checked));
  const text = el("span");
  text.append(el("span", "consent-name", label), el("span", "dim small consent-hint", hint));
  row.append(input, text);
  return row;
}

// Writes into `privacy` directly
export function consentFields(privacy, { disabled = false } = {}) {
  privacy.consents = { ...privacy.consents };
  const set = el("fieldset", "consent");
  set.append(
    el("legend", "field-label", "Hangi yapay zekâlar verini işleyebilir?"),
    el("p", "dim small", "Seçtiğine isteğin, proje özeti, ölçümler ve ilgili notların gider. Biri bile yeterli; seçmediğin kullanılmaz."),
  );
  for (const [id, label, hint] of PROVIDERS) {
    set.append(option(label, hint, Boolean(privacy.consents[id]), disabled, (on) => (privacy.consents[id] = on)));
  }
  set.append(
    option("Sesleri dinlesin", "Kısa kayıtlar ve aday sesler Antigravity'ye (Google) gönderilir. Kapalıyken ses bilgisayarında ölçülür.",
      Boolean(privacy.cloud_audio), disabled, (on) => (privacy.cloud_audio = on)),
    option("Çözülemeyen hataları bildir", "Hata analizi, açık GitHub hesabınla projeye kendiliğinden yazılır. Dosya, proje ve kişi adları çıkarılır.",
      Boolean(privacy.error_reports), disabled, (on) => (privacy.error_reports = on)),
  );
  return set;
}

// An unticked provider was still answered
export function answered(privacy) {
  return { ...privacy, consents: Object.fromEntries(PROVIDERS.map(([id]) => [id, Boolean(privacy.consents?.[id])])) };
}
