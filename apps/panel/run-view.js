import { btn, el, formatTime, formatValue, richText } from "./dom.js";
import { peak } from "./facets.js";
import { renderSteps, stepsOf } from "./steps.js";

export const TERMINAL_STATUSES = new Set(["done", "failed", "cancelled", "awaiting_human"]);

export const MODE_LABELS = {
  read_only: "Salt okunur",
  copilot: "Copilot",
  collaborative: "Birlikte",
  autonomous: "Otonom",
};

const ROLE_LABELS = {
  router: "Yönlendirici",
  producer: "Prodüktör",
  mix_engineer: "Miksaj",
  critic: "Eleştirmen",
  listener: "Dinleyici",
  curator: "Küratör",
  rhythm: "Ritim",
  diagnosis: "Hata analizi",
};

const RUN_STATUS_LABELS = {
  queued: "Sırada",
  running: "Çalışıyor",
  awaiting_approval: "Onay bekliyor",
  awaiting_human: "Müdahale bekliyor",
  done: "Tamamlandı",
  failed: "Hata",
  cancelled: "Durduruldu",
};

const RISK_TEXT = {
  R0: { label: "Değişiklik yok", text: "Yalnızca okuma, projede değişiklik yok." },
  R1: { label: "Düşük risk", text: "Küçük ve kolay geri alınabilir ayar değişikliği." },
  R2: { label: "Orta risk", text: "Kanal, mikser veya pattern yapısında değişiklik." },
  R3: { label: "Yüksek risk", text: "Kapsamlı değişiklik; uygulamadan önce farkları inceleyin." },
};

const OP_LABELS = {
  set_tempo: "Tempo",
  set_channel_volume: "Kanal sesi",
  set_channel_pan: "Kanal pan",
  set_channel_mute: "Kanal susturma",
  rename_channel: "Kanal adı",
  route_channel: "Mikser yönlendirme",
  set_mixer_volume: "Mikser sesi",
  set_mixer_pan: "Mikser pan",
  set_mixer_mute: "Mikser susturma",
  rename_mixer_track: "Mikser adı",
  create_pattern: "Pattern oluştur",
  write_notes: "Nota yaz",
  load_effect: "Efekt ekle",
  load_instrument: "Enstrüman ekle",
  set_plugin_param: "Plugin ayarı",
  add_sample_channel: "Ses ekle",
  arrange_patterns: "Playlist dizilişi",
};

const NON_PLAYABLE_EXTS = new Set([".wv", ".aif", ".aiff"]);

export function isPlayableSampleName(name) {
  if (!name) return true;
  const s = String(name).trim().toLowerCase();
  const dot = s.lastIndexOf(".");
  if (dot === -1) return true;
  return !NON_PLAYABLE_EXTS.has(s.slice(dot));
}

const RUBRIC_AREAS = [
  { key: "melody", label: "Melodi" },
  { key: "groove", label: "Groove" },
  { key: "sound", label: "Ses" },
  { key: "arrangement", label: "Düzenleme" },
  { key: "mix", label: "Miksaj" },
  { key: "master", label: "Master" },
  { key: "originality", label: "Özgünlük" },
];

const FEEDBACK_DECISIONS = [
  { value: "approve", label: "Onayla", cls: "btn-primary" },
  { value: "revise", label: "Revizyon iste", cls: "btn-secondary" },
  { value: "reject", label: "Reddet", cls: "btn-secondary" },
  { value: "skip", label: "Atla", cls: "btn-secondary" },
];

const FEEDBACK_DONE_LABELS = {
  approve: "Onaylandı",
  revise: "Revizyon istendi",
  reject: "Reddedildi",
  skip: "Atlandı",
};

function createEmptyRatings() {
  return {
    melody: null,
    groove: null,
    sound: null,
    arrangement: null,
    mix: null,
    master: null,
    originality: null,
  };
}

export function createRunState(run) {
  return {
    run: { ...run },
    tasks: [],
    taskIndex: new Map(),
    operations: [],
    steps: [], // tasks and operations in the order they happened
    heard: "",
    takes: {},
    notices: [],
    planBusy: false,
    planError: "",
    planStale: false,
    planResolved: null, // "approved" | "rejected" | null
    budgetLimitHit: false,
    kit: {
      busy: false,
      path: "",
      files: [],
      error: "",
    },
    feedback: {
      open: false,
      busy: false,
      submitted: false,
      decision: null,
      candidate: null,
      error: "",
      ratings: createEmptyRatings(),
      comment: "",
      genre: "",
      target: "",
    },
  };
}

export function applyRunEvent(item, event) {
  const data = event?.data && typeof event.data === "object" ? event.data : {};
  const type = event?.type || "";
  const at = Date.parse(event?.at) || 0;

  if (typeof data.calls_used === "number") {
    item.run.calls_used = data.calls_used;
  }
  if (data.budget && typeof data.budget === "object") {
    item.run.budget = { ...(item.run.budget || {}), ...data.budget };
  }

  switch (type) {
    case "run.started":
      item.run.status = "running";
      break;
    case "task.started": {
      const key = event.task_id || `${data.role || "task"}-${item.tasks.length}`;
      const existing = item.taskIndex.get(key);
      if (existing) {
        existing.state = "running";
        if (data.provider) existing.provider = data.provider;
        if (data.message) existing.message = data.message;
      } else {
        const entry = {
          key,
          role: data.role || "task",
          provider: data.provider || "",
          state: "running",
          message: data.message || "",
          start: at,
        };
        item.taskIndex.set(key, entry);
        item.tasks.push(entry);
        item.steps.push({ task: entry });
      }
      break;
    }
    case "task.completed": {
      const key = event.task_id || (item.tasks.length ? item.tasks[item.tasks.length - 1].key : "task");
      let entry = item.taskIndex.get(key);
      if (!entry) {
        entry = {
          key,
          role: data.role || "task",
          provider: data.provider || "",
          state: "done",
          message: "",
        };
        item.taskIndex.set(key, entry);
        item.tasks.push(entry);
        item.steps.push({ task: entry });
      }
      entry.end = at;
      entry.state = data.error || data.ok === false || data.status === "failed" ? "failed" : "done";
      if (data.provider) entry.provider = data.provider;
      if (data.message) entry.message = data.message;
      if (typeof data.calls_used !== "number" && typeof item.run.calls_used === "number") {
        item.run.calls_used += 1;
      }
      break;
    }
    case "plan.ready":
    case "approval.requested": {
      if (type === "plan.ready" && data.message) {
        const maker = item.tasks.filter((t) => t.role !== "listener").pop();
        if (maker) maker.message = data.message;
      }
      if (data.plan && typeof data.plan === "object") {
        item.run.plan = data.plan;
      }
      if (type === "approval.requested" || item.run.plan?.needs_approval) {
        item.run.status = "awaiting_approval";
        item.planResolved = null;
        item.planStale = false;
        item.planError = "";
      }
      break;
    }
    case "approval.resolved": {
      const dec = data.decision;
      if (dec === "approve" || dec === "approved") {
        item.planResolved = "approved";
        item.run.status = "running";
      } else if (dec === "reject" || dec === "rejected") {
        item.planResolved = "rejected";
      }
      if (data.message) item.notices.push({ kind: "info", text: data.message });
      break;
    }
    case "operation.applied":
    case "operation.failed": {
      const ok = type === "operation.applied";
      const opType = data.op || data.type || data.operation?.type || "işlem";
      const target = data.target || "";
      const op = {
        ok,
        op: opType,
        target,
        before: data.before,
        after: data.after,
        message: data.message || data.error || "",
      };
      item.operations.push(op);
      item.steps.push({ op });
      break;
    }
    case "beat.heard":
      if (typeof data.comment === "string") {
        item.heard = data.comment;
        const ear = item.tasks.filter((t) => t.role === "listener").pop();
        if (ear) ear.message = data.comment;
      }
      item.takes = data.takes || {};
      if (data.message) item.notices.push({ kind: "info", text: data.message });
      break;
    case "checkpoint.created":
    case "verify.completed":
    case "render.ready":
    case "analysis.ready":
    case "project.saved":
    case "audio.capture":
    case "playback.waiting":
    case "memory.learned":
    case "file.ready":
    case "restore.completed":
      if (data.message) item.notices.push({ kind: "info", text: data.message });
      break;
    case "diagnosis.ready":
      item.diagnosis = { text: data.message || "", url: data.url || "" };
      break;
    case "manual_change.detected":
    case "budget.limit":
      if (type === "budget.limit") item.budgetLimitHit = true;
      item.notices.push({
        kind: "warn",
        text: data.message || (type === "budget.limit" ? "Bütçe sınırına ulaşıldı." : "DAW içinde el ile değişiklik algılandı."),
      });
      break;
    case "run.completed":
      item.run.status = data.status || "done";
      if (typeof data.summary === "string") item.run.summary = data.summary;
      else if (typeof data.message === "string" && !item.run.summary) item.run.summary = data.message;
      break;
    case "run.failed":
      item.run.status = "failed";
      item.run.error = data.error || data.message || item.run.error || "Çalıştırma başarısız oldu.";
      break;
    case "run.cancelled":
      item.run.status = "cancelled";
      if (data.message) item.notices.push({ kind: "info", text: data.message });
      break;
    default:
      if (data.message) item.notices.push({ kind: "info", text: data.message });
      break;
  }
}

function opLabel(op) {
  return OP_LABELS[op] || op || "İşlem";
}

function sameLabel(a, b) {
  if (!a || !b) return false;
  return String(a).trim().toLocaleLowerCase("tr") === String(b).trim().toLocaleLowerCase("tr");
}

function formatCompactNum(v, decimals = 1) {
  if (Number.isInteger(v)) return String(v);
  return String(Number(v.toFixed(decimals)));
}

export function formatDiffValue(op, value) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "number" && Number.isFinite(value)) {
    if (op === "set_tempo") return `${formatCompactNum(value, 2)} BPM`;
    if (op === "set_mixer_volume") return `${formatCompactNum(value, 1)} dB`;
    if (op === "set_channel_volume") return `${Math.round(value * 100)}%`;
    if (op === "set_channel_pan" || op === "set_mixer_pan") {
      if (Math.abs(value) < 0.005) return "Merkez";
      return `${Math.round(Math.abs(value) * 100)}% ${value < 0 ? "sol" : "sağ"}`;
    }
    if (op === "route_channel") return `Mikser ${value}`;
  }
  return formatValue(value);
}

function roleLabel(role) {
  return ROLE_LABELS[role] || role || "Görev";
}

function renderPlan(slot, item, handlers) {
  const plan = item.run.plan;
  if (!plan) {
    slot.replaceChildren();
    slot.hidden = true;
    return;
  }

  const awaiting =
    item.run.status === "awaiting_approval" &&
    plan.needs_approval !== false &&
    item.planResolved === null;

  const signature = JSON.stringify({
    id: plan.id,
    rev: plan.base_revision,
    risk: plan.risk,
    summary: plan.proposal?.summary || "",
    awaiting,
    busy: item.planBusy,
    stale: item.planStale,
    err: item.planError,
    resolved: item.planResolved,
    over: TERMINAL_STATUSES.has(item.run.status),
    diffLen: Array.isArray(plan.diff) ? plan.diff.length : 0,
  });
  if (slot.dataset.sig === signature) return;
  slot.dataset.sig = signature;
  slot.hidden = false;

  // Once the run is over the plan folds into one line
  const over = TERMINAL_STATUSES.has(item.run.status) && !item.planError;
  const card = el(over ? "details" : "div", awaiting ? "plan-card" : "plan-card resolved");

  const header = el(over ? "summary" : "div", "plan-head");
  const riskInfo = RISK_TEXT[plan.risk] || { label: "Risk belirtilmedi", text: "" };
  header.append(
    el("strong", "plan-title", over ? "Plan" : "Önerilen plan"),
    el("span", `badge risk-${String(plan.risk || "r0").toLowerCase()}`, riskInfo.label),
  );
  card.append(header);

  const summaryText = plan.proposal?.summary || "";
  if (summaryText) {
    const sum = el("div", "plan-summary");
    richText(sum, summaryText);
    card.append(sum);
  }

  if (riskInfo.text) {
    card.append(el("p", "plan-risk-note", riskInfo.text));
  }

  const diffs = Array.isArray(plan.diff) ? plan.diff : [];
  const ops = Array.isArray(plan.proposal?.operations) ? plan.proposal.operations : [];

  if (diffs.length) {
    const list = el("ul", "diff-list");
    for (const d of diffs) {
      const li = el("li", "diff-item");
      const label = opLabel(d.op);
      const top = el("div", "diff-head");
      top.append(el("span", "diff-op", label));
      if (d.target && !sameLabel(label, d.target)) {
        top.append(el("span", "diff-target", String(d.target)));
      }
      if (d.op === "load_effect") {
        const change = el("div", "diff-change");
        change.append(el("code", "diff-after", formatValue(d.after)));
        li.append(top, change);
      } else {
        const change = el("div", "diff-change");
        change.append(
          el("code", "diff-before", formatDiffValue(d.op, d.before)),
          el("span", "diff-arrow", " → "),
          el("code", "diff-after", formatDiffValue(d.op, d.after)),
        );
        li.append(top, change);
      }
      list.append(li);
    }
    card.append(list);
  } else if (ops.length) {
    const list = el("ul", "diff-list");
    for (const op of ops) {
      const li = el("li", "diff-item");
      if (op.type === "load_effect") {
        const top = el("div", "diff-head");
        top.append(
          el("span", "diff-op", opLabel(op.type)),
          el("span", "diff-target", `Mixer ${op.track}`),
        );
        const change = el("div", "diff-change");
        change.append(el("code", "diff-after", String(op.plugin || "")));
        li.append(top, change);
      } else {
        li.append(el("span", "diff-op", opLabel(op.type)), el("code", "diff-after", formatValue(op)));
      }
      list.append(li);
    }
    card.append(list);
  }

  const uncertainties = Array.isArray(plan.proposal?.uncertainties)
    ? plan.proposal.uncertainties.filter(Boolean)
    : [];
  if (uncertainties.length) {
    const box = el("div", "plan-uncertainties");
    box.append(el("span", "plan-subhead", "Belirsizlikler"));
    const ul = el("ul");
    for (const u of uncertainties) ul.append(el("li", "", String(u)));
    box.append(ul);
    card.append(box);
  }

  if (item.planError) {
    const errEl = el("p", "inline-error", item.planError);
    errEl.setAttribute("role", "alert");
    card.append(errEl);
  }

  if (awaiting) {
    const meta = el("div", "plan-rev-note", `Temel revizyon: r${plan.base_revision}`);
    card.append(meta);
    const actions = el("div", "row plan-actions");
    const applyBtn = btn(
      item.planBusy ? "Uygulanıyor…" : "Uygula",
      () => handlers.onPlanDecision(item, "approve"),
      "btn-primary",
      { disabled: item.planBusy || item.planStale },
    );
    const rejectBtn = btn(
      "Reddet",
      () => handlers.onPlanDecision(item, "reject"),
      "btn-secondary",
      { disabled: item.planBusy || item.planStale },
    );
    actions.append(applyBtn, rejectBtn);
    card.append(actions);
  } else if (item.planResolved) {
    card.append(
      el(
        "p",
        "plan-status",
        item.planResolved === "approved" ? "Plan onaylandı ve uygulamaya alındı." : "Plan reddedildi.",
      ),
    );
  }

  slot.replaceChildren(card);
}

function renderKit(slot, item, context, handlers) {
  const samples = item.run.plan?.proposal?.samples;
  if (!Array.isArray(samples) || !samples.length) {
    slot.replaceChildren();
    slot.hidden = true;
    slot.dataset.sig = "";
    return;
  }

  const audioState = context.sampleAudio || {};
  const kit = item.kit;
  const sig = JSON.stringify({
    samples: samples.map((s) => [s.id, s.use, s.name, s.playable]),
    busy: kit.busy,
    path: kit.path,
    error: kit.error,
    playingId: audioState.playingId || "",
    loadingId: audioState.loadingId || "",
    audioErr: audioState.errorRunId === item.run.id ? audioState.error : "",
  });
  if (slot.dataset.sig === sig) return;
  slot.dataset.sig = sig;
  slot.hidden = false;

  const card = el("div", "kit-card");
  const head = el("div", "plan-head");
  head.append(
    el("strong", "plan-title", "Önerilen ses kiti"),
    el("span", "badge", `${samples.length} ses`),
  );
  card.append(head);

  const ul = el("ul", "kit-list");
  for (const s of samples) {
    const li = el("li", "kit-item");
    const info = el("div", "kit-info");
    const displayName = s.name || s.id;
    info.append(
      el("span", "kit-use", s.use || "Ses"),
      el("span", "kit-name", displayName),
    );
    li.append(info);

    const playable = s.playable !== false && isPlayableSampleName(displayName);
    if (playable) {
      const isPlaying = audioState.playingId === s.id;
      const isLoading = audioState.loadingId === s.id;
      li.append(
        btn(
          isLoading ? "Yükleniyor…" : isPlaying ? "Durdur" : "Dinle",
          () => handlers.onPlaySample(item, s),
          "btn-secondary btn-compact",
          {
            disabled: isLoading,
            "aria-pressed": String(isPlaying),
            "aria-label": `${displayName} sesini ${isPlaying ? "durdur" : "dinle"}`,
          },
        ),
      );
    } else {
      li.append(el("span", "dim small", "FL'de dinle"));
    }
    ul.append(li);
  }
  card.append(ul);

  if (audioState.errorRunId === item.run.id && audioState.error) {
    const errEl = el("p", "inline-error", audioState.error);
    errEl.setAttribute("role", "alert");
    card.append(errEl);
  }

  const actions = el("div", "row");
  actions.append(
    btn(
      kit.busy ? "Hazırlanıyor…" : "Kit klasörünü aç",
      () => handlers.onOpenKit(item),
      "btn-secondary",
      { disabled: kit.busy },
    ),
  );
  card.append(actions);

  if (kit.error) {
    const errEl = el("p", "inline-error", kit.error);
    errEl.setAttribute("role", "alert");
    card.append(errEl);
  }

  if (kit.path) {
    const okBox = el("div", "inline-good selectable-msg kit-ready");
    okBox.setAttribute("role", "status");
    okBox.append(
      el("p", "kit-ready-msg", "Hepsini Channel Rack'e sürükle, sonra beat'i yazdır"),
      el("code", "", kit.path),
    );
    card.append(okBox);
  }

  slot.replaceChildren(card);
}

function renderFeedback(slot, item, context, handlers) {
  const canFeedback =
    item.run.status === "done" &&
    Boolean(item.run.result_revision_id);

  if (!canFeedback) {
    slot.replaceChildren();
    slot.hidden = true;
    return;
  }

  const revisionId = item.run.result_revision_id;
  const fb = item.feedback;

  if (fb.submitted) {
    const sig = `submitted:${fb.decision}:${fb.candidate?.id || ""}`;
    if (slot.dataset.sig === sig) return;
    slot.dataset.sig = sig;
    slot.hidden = false;

    const doneBox = el("div", "feedback-done");
    doneBox.append(
      el(
        "span",
        "dim",
        `Değerlendirme kaydedildi (${FEEDBACK_DONE_LABELS[fb.decision] || fb.decision}).`,
      ),
    );
    if (fb.saved) doneBox.append(el("span", "dim", fb.saved));
    if (fb.candidate) {
      const candRow = el("div", "feedback-candidate");
      candRow.append(
        el("span", "", `Yeni tercih adayı: ${fb.candidate.claim}`),
        btn("Hafızada incele", () => handlers.onOpenMemory(), "btn-secondary"),
      );
      doneBox.append(candRow);
    }
    slot.replaceChildren(doneBox);
    return;
  }

  const sig = `form:${revisionId}:${fb.open}:${fb.busy}:${fb.error}`;
  // Avoid rebuilding while user interacts inside the open form unless busy/error/open toggled.
  if (slot.dataset.sig === sig) return;
  slot.dataset.sig = sig;
  slot.hidden = false;

  if (!fb.open) {
    const toggleRow = el("div", "feedback-collapsed");
    toggleRow.append(
      btn(
        "Bu revizyonu değerlendir",
        () => {
          fb.open = true;
          renderFeedback(slot, item, context, handlers);
        },
        "btn-secondary",
      ),
    );
    slot.replaceChildren(toggleRow);
    return;
  }

  const box = el("div", "feedback-card");
  const head = el("div", "feedback-head");
  head.append(
    el("strong", "", "Revizyon değerlendirmesi"),
    btn(
      "Gizle",
      () => {
        fb.open = false;
        renderFeedback(slot, item, context, handlers);
      },
      "btn-icon",
      { "aria-label": "Değerlendirme formunu gizle" },
    ),
  );
  box.append(head);

  const rubric = el("div", "rubric-grid");
  for (const area of RUBRIC_AREAS) {
    const row = el("div", "rubric-row");
    row.append(el("span", "rubric-label", area.label));
    const group = el("div", "rubric-scores");
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", `${area.label} puanı (isteğe bağlı)`);

    const buttons = [];
    for (let score = 1; score <= 5; score += 1) {
      const b = btn(
        String(score),
        () => {
          fb.ratings[area.key] = fb.ratings[area.key] === score ? null : score;
          buttons.forEach((other, idx) => {
            other.setAttribute("aria-pressed", String(fb.ratings[area.key] === idx + 1));
          });
        },
        "btn-chip",
        {
          disabled: fb.busy,
          "aria-pressed": String(fb.ratings[area.key] === score),
          "aria-label": `${area.label}: ${score} / 5`,
        },
      );
      buttons.push(b);
      group.append(b);
    }
    row.append(group);
    rubric.append(row);
  }
  box.append(rubric);

  const fields = el("div", "feedback-fields");
  const commentInput = el("textarea", "field-input");
  commentInput.rows = 2;
  commentInput.placeholder = "Yorum (isteğe bağlı)";
  commentInput.setAttribute("aria-label", "Değerlendirme yorumu");
  commentInput.value = fb.comment;
  commentInput.disabled = fb.busy;
  commentInput.addEventListener("input", () => {
    fb.comment = commentInput.value;
  });

  const metaRow = el("div", "field-pair");
  const genreInput = el("input", "field-input");
  genreInput.type = "text";
  genreInput.placeholder = "Tür (isteğe bağlı)";
  genreInput.setAttribute("aria-label", "Müzik türü");
  genreInput.value = fb.genre;
  genreInput.disabled = fb.busy;
  genreInput.addEventListener("input", () => {
    fb.genre = genreInput.value;
  });

  const targetInput = el("input", "field-input");
  targetInput.type = "text";
  targetInput.placeholder = "Hedef (isteğe bağlı)";
  targetInput.setAttribute("aria-label", "Değerlendirme hedefi");
  targetInput.value = fb.target;
  targetInput.disabled = fb.busy;
  targetInput.addEventListener("input", () => {
    fb.target = targetInput.value;
  });

  metaRow.append(genreInput, targetInput);
  fields.append(commentInput, metaRow);
  box.append(fields);

  if (fb.error) {
    const err = el("p", "inline-error", fb.error);
    err.setAttribute("role", "alert");
    box.append(err);
  }

  const actions = el("div", "row feedback-actions");
  for (const dec of FEEDBACK_DECISIONS) {
    actions.append(
      btn(
        fb.busy ? "Gönderiliyor…" : dec.label,
        () => handlers.onSubmitFeedback(item, revisionId, dec.value),
        dec.cls,
        { disabled: fb.busy },
      ),
    );
  }
  box.append(actions);

  slot.replaceChildren(box);
}

const runSteps = (item, providerLabel) =>
  stepsOf(item, {
    providerLabel,
    roleLabel,
    opLabel,
    change: (op) => {
      const parts = [];
      if (op.target && !sameLabel(opLabel(op.op), op.target)) parts.push(op.target);
      if (op.ok && (op.before !== undefined || op.after !== undefined)) {
        const old = op.before == null || op.before === "okunamadı" ? "" : `${formatDiffValue(op.op, op.before)} → `;
        parts.push(old + formatDiffValue(op.op, op.after));
      }
      if (op.message) parts.push(op.message);
      return parts.join(": ");
    },
  });

function nowDoing(item) {
  if (item.run.status === "awaiting_approval") return "Onayını bekliyorum";
  const task = item.tasks[item.tasks.length - 1];
  if (task?.state === "running") return task.role === "listener" ? "Dinliyorum" : "Üzerinde çalışıyorum";
  return item.run.status === "queued" ? "Sıraya aldım" : "Uyguluyorum";
}

/** The first sentence becomes the headline when it is short enough to be one. */
function splitResult(summary) {
  const text = (summary || "").trim();
  const m = text.match(/^([^\n]{1,90}?)(?:[.](?=\s|$)|(?<=[!?])(?=\s|$)|(?=\n|$))\s*([\s\S]*)$/);
  return m && !/^[-*#`]/.test(text) ? [m[1], m[2]] : ["", text];
}

function renderTakes(slot, item, context, handlers) {
  const audio = context.sampleAudio || {};
  const takes = [["old", "Eski hâli"], ["new", "Yeni hâli"]].filter(([k]) => item.takes[k]?.id);
  const failed = audio.errorRunId === item.run.id ? audio.error : "";
  const sig = JSON.stringify([takes.map(([k]) => item.takes[k].id), audio.playingId, audio.loadingId, failed]);
  if (slot.dataset.sig === sig) return;
  slot.dataset.sig = sig;
  slot.hidden = !takes.length;
  const focused = slot.contains(document.activeElement) ? document.activeElement.dataset.take : "";
  slot.replaceChildren(
    ...takes.map(([key, label]) => {
      const { id, peaks } = item.takes[key];
      const playing = audio.playingId === id;
      const b = btn("", () => handlers.onPlaySample(item, { id, take: true }), `take take-${key}`, {
        disabled: audio.loadingId === id,
        "aria-pressed": String(playing),
        "aria-label": `${label}: ${playing ? "durdur" : "dinle"}`,
      });
      b.dataset.take = key;
      const bars = el("span", "take-bars");
      for (const p of peaks || []) {
        const bar = el("i");
        bar.style.height = `${Math.max(6, Math.round(p * 100))}%`;
        bars.append(bar);
      }
      b.append(el("span", playing ? "take-stop" : "take-play"), bars, el("span", "take-name", label));
      return b;
    }),
  );
  if (failed && takes.length) slot.append(el("p", "inline-error", failed));
  if (focused) slot.querySelector(`[data-take="${focused}"]`)?.focus();
}

export function mountOrUpdateRun(container, existingNode, item, context, handlers) {
  let root = existingNode;
  if (!root) {
    root = el("article", "run-entry");
    root.dataset.runId = item.run.id;

    const ask = el("div", "user");
    ask.append(el("p", "user-text"), el("div", "user-meta"));

    const errorSlot = el("p", "inline-error");
    errorSlot.hidden = true;
    const details = el("details", "run-details");
    details.append(el("summary", "", "Ayrıntılar"), el("div", "run-notices"));

    const result = el("div", "step result lane-maker");
    const body = el("div");
    body.append(
      el("strong", "step-who"),
      el("h2", "headline"),
      el("div", "run-meta"),
      el("div", "assistant"),
      el("div", "takes"),
      el("div", "run-plan"),
      el("div", "run-kit"),
      errorSlot,
      el("p", "diagnosis"),
      el("div", "run-feedback"),
      details,
    );
    result.append(peak(30), body);
    const flow = el("div", "flow");
    flow.append(el("ol", "steps"), result);
    root.append(ask, flow);
    container.append(root);
  }

  const [userBubble, flow] = root.children;
  const [stepsSlot, resultRow] = flow.children;
  const [
    whoSlot,
    headSlot,
    metaBar,
    summarySlot,
    takesSlot,
    planSlot,
    kitSlot,
    errorSlot,
    diagnosisSlot,
    feedbackSlot,
    detailsSlot,
  ] = resultRow.lastChild.children;
  const noticesSlot = detailsSlot.lastChild;

  // 1. The request
  const [userText, userMeta] = userBubble.children;
  if (userText.textContent !== item.run.prompt) {
    userText.textContent = item.run.prompt;
  }
  const metaPieces = [MODE_LABELS[item.run.mode] || item.run.mode];
  if (typeof item.run.base_revision === "number") metaPieces.push(`r${item.run.base_revision}`);
  if (item.run.start_at) metaPieces.push(formatTime(item.run.start_at));
  userMeta.textContent = metaPieces.filter(Boolean).join(", ");

  // 2. The result, large; a working step already says what happens now
  const { status } = item.run;
  const isRunning = !TERMINAL_STATUSES.has(status);
  const steps = runSteps(item, context.providerLabel || String);
  const busy = steps.some((x) => x.state === "running");
  let [first, rest] = isRunning ? [busy ? "" : nowDoing(item), ""] : splitResult(item.run.summary);
  if (item.heard && /^\d+ işlem uygulandı/.test(first)) {
    // The listener's verdict says more than the number of operations
    const [verdict, more] = splitResult(item.heard);
    const ear = steps.filter((x) => x.lane === "ear").pop();
    if (verdict) [first, rest] = [verdict, item.run.summary];
    if (verdict && ear) ear.text = more;
  }
  if (status === "awaiting_approval" && item.run.plan) {
    const maker = steps.filter((x) => x.lane === "maker").pop();
    if (maker) maker.text = ""; // the plan card below says it
  }
  const label = RUN_STATUS_LABELS[status] || status;
  whoSlot.textContent = status === "done" ? "Sonuç" : label;
  resultRow.hidden = busy && !item.run.plan;
  headSlot.textContent = first;
  headSlot.hidden = !first;
  headSlot.classList.toggle("long", first.length > 44);
  resultRow.className = `step result lane-maker${status === "failed" ? " step-failed" : ""}`;

  // 3. Status and budget
  const maxCalls = item.run.budget?.max_calls;
  const callsUsed = typeof item.run.calls_used === "number" ? item.run.calls_used : 0;
  const limitReached =
    item.budgetLimitHit || (typeof maxCalls === "number" && callsUsed >= maxCalls);
  metaBar.hidden = typeof maxCalls !== "number" || !(isRunning || limitReached);
  metaBar.className = limitReached ? "run-meta warn-text" : "run-meta";
  metaBar.textContent = `${callsUsed}/${maxCalls} model çağrısı`;

  // 4. Steps
  renderSteps(stepsSlot, steps);

  // 5. Error analysis and notable notices
  const { text = "", url = "" } = item.diagnosis || {};
  diagnosisSlot.hidden = !text;
  diagnosisSlot.replaceChildren(text);
  if (url.startsWith("https://github.com/")) {
    const link = el("a", "credit-link", url.includes("/issues/new") ? "Kaydı aç ve gönder" : "Kaydı gör");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    diagnosisSlot.append(" ", link);
  }
  if (item.notices.length) {
    noticesSlot.hidden = false;
    noticesSlot.replaceChildren(
      ...item.notices.map((n) => el("p", n.kind === "warn" ? "run-notice warn" : "run-notice", n.text)),
    );
  } else {
    noticesSlot.hidden = true;
    noticesSlot.replaceChildren();
  }

  detailsSlot.hidden = !item.notices.length;

  // 6. Plan card & recommended sample kit
  renderPlan(planSlot, item, handlers);
  renderKit(kitSlot, item, context, handlers);

  // 7. The rest of the result, the two takes and the error
  summarySlot.hidden = !rest;
  if (summarySlot.dataset.text !== rest) {
    summarySlot.dataset.text = rest;
    richText(summarySlot, rest);
  }
  renderTakes(takesSlot, item, context, handlers);
  if (item.run.error) {
    errorSlot.hidden = false;
    errorSlot.textContent = item.run.error;
  } else {
    errorSlot.hidden = true;
    errorSlot.textContent = "";
  }

  // 8. Feedback widget
  renderFeedback(feedbackSlot, item, context, handlers);

  return root;
}
